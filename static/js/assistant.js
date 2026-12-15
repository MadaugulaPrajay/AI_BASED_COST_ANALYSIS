(function () {
  function getCsrfToken() {
    const meta = document.querySelector('meta[name="csrf-token"]');
    return meta ? meta.getAttribute("content") || "" : "";
  }

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  function makeListCard(title, items, fallbackText) {
    const card = el("div", "explain-card");
    card.appendChild(el("h4", "", title));
    if (Array.isArray(items) && items.length > 0) {
      const ul = el("ul");
      items.forEach((entry) => ul.appendChild(el("li", "", entry)));
      card.appendChild(ul);
    } else {
      card.appendChild(el("p", "", fallbackText || "None noted."));
    }
    return card;
  }

  function updateUsageBadge(used, limit) {
    const badge = document.getElementById("usage-badge");
    if (badge && used !== undefined && limit !== undefined) {
      badge.textContent = `Daily requests: ${used} / ${limit}`;
    }
  }

  function appendChatTurn(prompt, mode, reply) {
    const feed = document.getElementById("chat-feed");
    const emptyHint = document.getElementById("empty-chat-hint");
    if (emptyHint) emptyHint.remove();

    const turn = el("div", "chat-turn");
    const userDiv = el("div", "chat-user");
    const strong = el("strong", "", `You (${mode}): `);
    userDiv.appendChild(strong);
    userDiv.appendChild(document.createTextNode(prompt));
    turn.appendChild(userDiv);

    const ans = el("div", "", reply.answer || "");
    ans.style.whiteSpace = "pre-line";
    turn.appendChild(ans);

    const explainBox = el("div", "explain-box");
    explainBox.appendChild(makeListCard("Information Used", reply.information_used));
    explainBox.appendChild(makeListCard("Assumptions Made", reply.assumptions_made));

    const reasonCard = el("div", "explain-card");
    reasonCard.appendChild(el("h4", "", "Reasoning"));
    reasonCard.appendChild(el("p", "", reply.reasoning || "Derived from verified SQLite project records."));
    explainBox.appendChild(reasonCard);

    explainBox.appendChild(
      makeListCard("Missing Info & Uncertainty", reply.missing_information_and_uncertainty)
    );
    turn.appendChild(explainBox);

    if (reply.engineering_warning) {
      turn.appendChild(el("div", "ai-warning", reply.engineering_warning));
    }

    feed.appendChild(turn);
    feed.scrollTop = feed.scrollHeight;
  }

  async function sendAssistantQuery(prompt, mode) {
    const form = document.getElementById("assistant-chat-form");
    const status = document.getElementById("chat-status");
    const submitBtn = document.getElementById("chat-submit-btn");
    const url = form.getAttribute("data-ask-url");

    submitBtn.disabled = true;
    status.textContent = "Querying project data and Gemini...";

    try {
      const resp = await fetch(url, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-CSRFToken": getCsrfToken(),
        },
        body: JSON.stringify({ prompt, mode }),
      });
      const data = await resp.json();
      if (!resp.ok || !data.ok) {
        status.textContent = data.message || "Assistant request failed.";
        return;
      }
      updateUsageBadge(data.usage_today, data.daily_limit);
      appendChatTurn(prompt, mode, data.reply);
      status.textContent = `Answered via ${data.model}`;
      document.getElementById("chat-prompt").value = "";
    } catch (_err) {
      status.textContent = "Network error communicating with assistant endpoint.";
    } finally {
      submitBtn.disabled = false;
    }
  }

  function renderExtractionCards(extraction, approveUrl) {
    const container = document.getElementById("extraction-results");
    container.innerHTML = "";

    const summaryNote = el("div", "note");
    summaryNote.appendChild(el("strong", "", "Extracted Summary: "));
    summaryNote.appendChild(document.createTextNode(extraction.summary || ""));
    container.appendChild(summaryNote);

    if (Array.isArray(extraction.overall_missing_information) && extraction.overall_missing_information.length) {
      const missBox = el("div", "missing-alert");
      missBox.appendChild(el("strong", "", "Overall Missing Dimensions / Info: "));
      missBox.appendChild(document.createTextNode(extraction.overall_missing_information.join(" · ")));
      container.appendChild(missBox);
    }

    (extraction.proposed_items || []).forEach((item, idx) => {
      const card = el("form", "extract-card stack");
      card.method = "post";
      card.action = approveUrl;

      const hiddenCsrf = el("input");
      hiddenCsrf.type = "hidden";
      hiddenCsrf.name = "csrf_token";
      hiddenCsrf.value = getCsrfToken();
      card.appendChild(hiddenCsrf);

      const head = el("div", "section-head");
      head.style.margin = "0";
      head.appendChild(el("h3", "", `${idx + 1}. ${item.activity_name} (${item.unit})`));
      head.appendChild(
        el(
          "span",
          `badge ${item.ready_for_python_engine ? "add" : "provisional"}`,
          item.ready_for_python_engine ? "Ready for Python Engine" : "Needs Missing Inputs"
        )
      );
      card.appendChild(head);

      card.appendChild(el("p", "small muted", item.is_code));

      if (item.missing_inputs && item.missing_inputs.length) {
        const alert = el("div", "missing-alert");
        alert.appendChild(el("strong", "", "Missing / Required Inputs: "));
        alert.appendChild(document.createTextNode(item.missing_inputs.join(" · ")));
        card.appendChild(alert);
      }

      if (item.python_preview_summary) {
        const prev = el("div", "note");
        prev.style.margin = "4px 0";
        prev.appendChild(el("strong", "", "Python Engine Preview: "));
        prev.appendChild(document.createTextNode(item.python_preview_summary));
        card.appendChild(prev);
      }

      const hiddenActivity = el("input");
      hiddenActivity.type = "hidden";
      hiddenActivity.name = "activity";
      hiddenActivity.value = item.activity_key;
      card.appendChild(hiddenActivity);

      const metaGrid = el("div", "form-grid");
      const descLabel = el("label", "", "BOQ Description");
      const descInput = el("input");
      descInput.name = "boq_description";
      descInput.value = item.boq_description || item.activity_name;
      descInput.required = true;
      descLabel.appendChild(descInput);
      metaGrid.appendChild(descLabel);

      const rateLabel = el("label", "", `Unit Rate (₹ / ${item.unit})`);
      const rateInput = el("input");
      rateInput.type = "number";
      rateInput.name = "rate";
      rateInput.min = "0";
      rateInput.step = "0.01";
      rateInput.value = "0";
      rateLabel.appendChild(rateInput);
      metaGrid.appendChild(rateLabel);
      card.appendChild(metaGrid);

      if (item.method_field) {
        const mLabel = el("label", "", "Calculation Method / Mode");
        const mInput = el("input");
        mInput.name = item.method_field;
        mInput.value = item.method_value || "";
        mLabel.appendChild(mInput);
        card.appendChild(mLabel);
      }

      const dimGrid = el("div", "mini-grid");
      (item.fields || []).forEach((f) => {
        const isMissing = f.value === null || f.value === undefined || f.value === "";
        const lbl = el("label", isMissing ? "field-missing" : "", f.label);
        const inp = el("input");
        inp.type = "number";
        inp.name = f.name;
        inp.min = "0";
        inp.step = "0.001";
        if (!isMissing) inp.value = String(f.value);
        else inp.placeholder = "Required if used";
        lbl.appendChild(inp);
        dimGrid.appendChild(lbl);
      });
      card.appendChild(dimGrid);

      if (item.supports_openings && item.openings && item.openings.length) {
        const opBox = el("div", "breakdown-box");
        opBox.appendChild(el("strong", "small", "Extracted Openings / Cutouts (editable):"));
        item.openings.forEach((op) => {
          const row = el("div", "opening-row");
          row.style.marginTop = "6px";
          [
            ["opening_label[]", "text", op.label || "Opening", "Label"],
            ["opening_nos[]", "number", op.nos ?? 1, "Nos"],
            ["opening_width[]", "number", op.width ?? "", "Width (m)"],
            ["opening_height[]", "number", op.height ?? "", "Height (m)"],
          ].forEach(([fname, ftype, val, lblText]) => {
            const lbl = el("label", "", lblText);
            const inp = el("input");
            inp.name = fname;
            inp.type = ftype;
            if (ftype === "number") {
              inp.min = "0";
              inp.step = "0.001";
            }
            inp.value = val === null || val === undefined ? "" : String(val);
            lbl.appendChild(inp);
            row.appendChild(lbl);
          });
          opBox.appendChild(row);
        });
        card.appendChild(opBox);
      }

      const exp = el("div", "explain-box");
      exp.appendChild(makeListCard("Assumptions", item.assumptions));
      const rCard = el("div", "explain-card");
      rCard.appendChild(el("h4", "", "Extraction Reasoning"));
      rCard.appendChild(el("p", "", item.reasoning || "Extracted strictly from user text."));
      exp.appendChild(rCard);
      card.appendChild(exp);

      const submitBtn = el("button", "button primary", "Approve & Calculate via Python IS 1200 Engine →");
      submitBtn.type = "submit";
      card.appendChild(submitBtn);

      container.appendChild(card);
    });

    if (extraction.engineering_warning) {
      container.appendChild(el("div", "ai-warning", extraction.engineering_warning));
    }
  }

  document.addEventListener("DOMContentLoaded", () => {
    const chatForm = document.getElementById("assistant-chat-form");
    if (chatForm) {
      chatForm.addEventListener("submit", (e) => {
        e.preventDefault();
        const prompt = document.getElementById("chat-prompt").value.trim();
        if (prompt) sendAssistantQuery(prompt, "chat");
      });
    }

    document.querySelectorAll("[data-quick-mode]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const mode = btn.getAttribute("data-quick-mode");
        const prompt = btn.getAttribute("data-quick-prompt");
        sendAssistantQuery(prompt, mode);
      });
    });

    const extractForm = document.getElementById("nl-extract-form");
    if (extractForm) {
      extractForm.addEventListener("submit", async (e) => {
        e.preventDefault();
        const textVal = document.getElementById("extract-text").value.trim();
        const status = document.getElementById("extract-status");
        const btn = document.getElementById("extract-btn");
        const url = extractForm.getAttribute("data-extract-url");
        const approveUrl = extractForm.getAttribute("data-approve-url");

        btn.disabled = true;
        status.textContent = "Extracting structured parameters...";

        try {
          const resp = await fetch(url, {
            method: "POST",
            headers: {
              "Content-Type": "application/json",
              "X-CSRFToken": getCsrfToken(),
            },
            body: JSON.stringify({ description: textVal }),
          });
          const data = await resp.json();
          if (!resp.ok || !data.ok) {
            status.textContent = data.message || "Extraction failed.";
            return;
          }
          updateUsageBadge(data.usage_today, data.daily_limit);
          renderExtractionCards(data.extraction, approveUrl);
          status.textContent = `Extracted via ${data.model}. Review & approve below.`;
        } catch (_err) {
          status.textContent = "Network error communicating with extraction endpoint.";
        } finally {
          btn.disabled = false;
        }
      });
    }
  });
})();
