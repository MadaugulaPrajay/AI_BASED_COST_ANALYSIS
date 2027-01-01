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

  let currentExtraction = null;
  let currentExtractLogId = null;

  function updateBoqHeaderSummary(totals, itemsCount) {
    const elSummary = document.getElementById("boq-header-summary");
    if (!elSummary || !totals || itemsCount === undefined) return;
    const areaAttr = elSummary.getAttribute("data-area") || Number(totals.total_built_up_area || 0).toFixed(2);
    const grandFmt = Number(totals.grand_total || 0).toLocaleString("en-IN", {
      minimumFractionDigits: 2,
      maximumFractionDigits: 2,
    });
    elSummary.innerHTML = "";
    elSummary.appendChild(document.createTextNode("Verified BOQ Total: "));
    elSummary.appendChild(el("strong", "", `₹${grandFmt}`));
    elSummary.appendChild(document.createTextNode(` · ${areaAttr} m² total · ${itemsCount} item(s)`));
  }

  function serializeCardPayload(card, cardIndex) {
    const payload = {
      card_index: cardIndex,
      extract_log_id: currentExtractLogId,
      openings: [],
    };
    const scalarInputs = card.querySelectorAll("input[name]");
    const opLabels = [];
    const opNos = [];
    const opWidths = [];
    const opHeights = [];

    scalarInputs.forEach((inp) => {
      const name = inp.name;
      if (name === "csrf_token") return;
      if (name === "opening_label[]") opLabels.push(inp.value);
      else if (name === "opening_nos[]") opNos.push(inp.value);
      else if (name === "opening_width[]") opWidths.push(inp.value);
      else if (name === "opening_height[]") opHeights.push(inp.value);
      else payload[name] = inp.value;
    });

    const totalOps = Math.max(opLabels.length, opNos.length, opWidths.length, opHeights.length);
    for (let i = 0; i < totalOps; i++) {
      payload.openings.push({
        label: opLabels[i] || `Opening #${i + 1}`,
        nos: opNos[i] || "1",
        width: opWidths[i] || "",
        height: opHeights[i] || "",
      });
    }
    return payload;
  }

  function updateBatchBarCounters() {
    const bar = document.getElementById("extract-batch-counts");
    const approveAllBtn = document.getElementById("approve-all-btn");
    const cards = Array.from(document.querySelectorAll("#extraction-results form.extract-card"));
    if (!bar || !cards.length) return;
    const total = cards.length;
    const approved = cards.filter((c) => c.dataset.approved === "1").length;
    const readyPending = cards.filter(
      (c) => c.dataset.approved !== "1" && (c.dataset.ready === "1" || c.dataset.userEdited === "1")
    ).length;

    bar.textContent = `${total} extracted · ${approved} approved · ${total - approved} pending`;
    if (approveAllBtn) {
      approveAllBtn.disabled = readyPending === 0;
      approveAllBtn.textContent =
        readyPending > 0
          ? `Approve & Calculate All Ready Items (${readyPending}) →`
          : "All Ready Items Approved ✓";
    }
  }

  function markCardApproved(card, savedItem) {
    card.dataset.approved = "1";
    card.classList.add("is-approved");
    const badge = card.querySelector("[data-role='card-badge']");
    if (badge) {
      badge.className = "badge add";
      badge.textContent = "Approved ✓";
    }
    const errBox = card.querySelector("[data-role='card-error']");
    if (errBox) errBox.remove();

    let savedBanner = card.querySelector("[data-role='card-saved']");
    if (!savedBanner) {
      savedBanner = el("div", "note");
      savedBanner.setAttribute("data-role", "card-saved");
      savedBanner.style.marginTop = "6px";
      card.appendChild(savedBanner);
    }
    savedBanner.innerHTML = "";
    const qtyText = Number(savedItem.quantity || 0).toFixed(3);
    const amtFmt = Number(savedItem.amount || 0).toLocaleString("en-IN", {
      minimumFractionDigits: 2,
      maximumFractionDigits: 2,
    });
    savedBanner.appendChild(
      el("strong", "", `Saved to BOQ: ${qtyText} ${savedItem.unit || ""} · Amount: ₹${amtFmt} `)
    );
    if (savedItem.measurements_url) {
      const mbLink = el("a", "small", "View Measurement Book & Rate Analysis →");
      mbLink.href = savedItem.measurements_url;
      mbLink.style.marginLeft = "8px";
      savedBanner.appendChild(mbLink);
    }

    const submitBtn = card.querySelector("button[type='submit']");
    if (submitBtn) {
      submitBtn.disabled = true;
      submitBtn.textContent = "Approved & Calculated ✓";
      submitBtn.className = "button";
    }
    updateBatchBarCounters();
  }

  function showCardError(card, message) {
    let errBox = card.querySelector("[data-role='card-error']");
    if (!errBox) {
      errBox = el("div", "missing-alert");
      errBox.setAttribute("data-role", "card-error");
      const btn = card.querySelector("button[type='submit']");
      if (btn) card.insertBefore(errBox, btn);
      else card.appendChild(errBox);
    }
    errBox.innerHTML = "";
    errBox.appendChild(el("strong", "", "Python Validation: "));
    errBox.appendChild(document.createTextNode(message || "Check missing or invalid inputs."));
  }

  async function approveSingleCard(card, cardIndex, approveUrl) {
    const submitBtn = card.querySelector("button[type='submit']");
    if (card.dataset.approved === "1") return;
    if (submitBtn) {
      submitBtn.disabled = true;
      submitBtn.textContent = "Calculating via Python Engine...";
    }

    try {
      const payload = serializeCardPayload(card, cardIndex);
      const resp = await fetch(approveUrl, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-CSRFToken": getCsrfToken(),
          "X-Requested-With": "fetch",
        },
        body: JSON.stringify(payload),
      });
      const data = await resp.json();
      if (!resp.ok || !data.ok) {
        showCardError(card, data.message || "Could not approve item.");
        if (submitBtn) {
          submitBtn.disabled = false;
          submitBtn.textContent = "Approve & Calculate via Python IS 1200 Engine →";
        }
        return;
      }
      markCardApproved(card, data.item);
      updateBoqHeaderSummary(data.totals, data.items_count);
      const status = document.getElementById("extract-status");
      if (status) {
        status.textContent = `Approved '${data.item.description}' (${Number(data.item.quantity).toFixed(3)} ${data.item.unit}). Remaining items stay below.`;
      }
    } catch (_err) {
      showCardError(card, "Network error submitting approval.");
      if (submitBtn) {
        submitBtn.disabled = false;
        submitBtn.textContent = "Approve & Calculate via Python IS 1200 Engine →";
      }
    }
  }

  async function approveAllReadyCards(approveAllUrl) {
    const status = document.getElementById("extract-status");
    const approveAllBtn = document.getElementById("approve-all-btn");
    const cards = Array.from(document.querySelectorAll("#extraction-results form.extract-card"));
    const candidates = cards
      .map((card, idx) => ({ card, idx }))
      .filter(({ card }) => card.dataset.approved !== "1" && (card.dataset.ready === "1" || card.dataset.userEdited === "1"));

    if (!candidates.length) {
      if (status) status.textContent = "Fill any missing dimensions in the pending cards above first.";
      return;
    }

    if (approveAllBtn) {
      approveAllBtn.disabled = true;
      approveAllBtn.textContent = `Calculating ${candidates.length} item(s)...`;
    }
    if (status) status.textContent = `Approving and calculating ${candidates.length} item(s) via Python IS 1200 engine...`;

    try {
      const itemsPayload = candidates.map(({ card, idx }) => serializeCardPayload(card, idx));
      const resp = await fetch(approveAllUrl, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-CSRFToken": getCsrfToken(),
          "X-Requested-With": "fetch",
        },
        body: JSON.stringify({
          extract_log_id: currentExtractLogId,
          items: itemsPayload,
        }),
      });
      const data = await resp.json();
      if (!resp.ok || !data.ok) {
        if (status) status.textContent = data.message || "Batch approval failed.";
        updateBatchBarCounters();
        return;
      }

      (data.results || []).forEach((res) => {
        const card = cards[res.card_index];
        if (!card) return;
        if (res.ok && res.item) {
          markCardApproved(card, res.item);
        } else {
          showCardError(card, res.message || "Missing or invalid dimensions.");
        }
      });

      updateBoqHeaderSummary(data.totals, data.items_count);
      updateBatchBarCounters();
      if (status) {
        status.textContent = data.message || `Approved ${data.approved_count} item(s).`;
      }
    } catch (_err) {
      if (status) status.textContent = "Network error during batch approval.";
      updateBatchBarCounters();
    }
  }

  function renderExtractionCards(extraction, approveUrl, approveAllUrl, dismissUrl) {
    currentExtraction = extraction;
    const container = document.getElementById("extraction-results");
    container.innerHTML = "";
    const items = (extraction && extraction.proposed_items) || [];
    if (!items.length) return;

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

    const batchBar = el("div", "section-head");
    batchBar.style.margin = "12px 0";
    batchBar.style.padding = "10px 12px";
    batchBar.style.borderRadius = "10px";
    batchBar.style.border = "1px solid var(--border, #c8dce7)";

    const countsSpan = el("span", "small muted", "");
    countsSpan.id = "extract-batch-counts";
    batchBar.appendChild(countsSpan);

    const batchActions = el("div", "actions");
    const approveAllBtn = el("button", "button primary", "Approve & Calculate All Ready Items →");
    approveAllBtn.type = "button";
    approveAllBtn.id = "approve-all-btn";
    approveAllBtn.addEventListener("click", () => approveAllReadyCards(approveAllUrl));
    batchActions.appendChild(approveAllBtn);

    if (dismissUrl) {
      const dismissBtn = el("button", "button", "Clear Extracted List");
      dismissBtn.type = "button";
      dismissBtn.id = "dismiss-extraction-btn";
      dismissBtn.addEventListener("click", async () => {
        try {
          await fetch(dismissUrl, {
            method: "POST",
            headers: {
              "Content-Type": "application/json",
              "X-CSRFToken": getCsrfToken(),
              "X-Requested-With": "fetch",
            },
            body: JSON.stringify({ extract_log_id: currentExtractLogId }),
          });
        } catch (_err) {
          // Ignore network glitches while clearing UI
        }
        container.innerHTML = "";
        currentExtraction = null;
        currentExtractLogId = null;
        const st = document.getElementById("extract-status");
        if (st) st.textContent = "Extracted list cleared.";
      });
      batchActions.appendChild(dismissBtn);
    }
    batchBar.appendChild(batchActions);
    container.appendChild(batchBar);

    items.forEach((item, idx) => {
      const isAlreadyApproved = Boolean(item.approved && item.approved_item_id);
      const card = el("form", "extract-card stack");
      card.method = "post";
      card.action = approveUrl;
      card.dataset.cardIndex = String(idx);
      card.dataset.ready = item.ready_for_python_engine ? "1" : "0";
      card.dataset.approved = isAlreadyApproved ? "1" : "0";

      const hiddenCsrf = el("input");
      hiddenCsrf.type = "hidden";
      hiddenCsrf.name = "csrf_token";
      hiddenCsrf.value = getCsrfToken();
      card.appendChild(hiddenCsrf);

      const head = el("div", "section-head");
      head.style.margin = "0";
      head.appendChild(el("h3", "", `${idx + 1}. ${item.activity_name} (${item.unit})`));
      const badge = el(
        "span",
        `badge ${isAlreadyApproved || item.ready_for_python_engine ? "add" : "provisional"}`,
        isAlreadyApproved
          ? "Approved ✓"
          : item.ready_for_python_engine
          ? "Ready for Python Engine"
          : "Needs Missing Inputs"
      );
      badge.setAttribute("data-role", "card-badge");
      head.appendChild(badge);
      card.appendChild(head);

      card.appendChild(el("p", "small muted", item.is_code));

      if (item.missing_inputs && item.missing_inputs.length && !isAlreadyApproved) {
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
      descInput.value = item.approved_description || item.boq_description || item.activity_name;
      descInput.required = true;
      descLabel.appendChild(descInput);
      metaGrid.appendChild(descLabel);

      const rateLabel = el("label", "", `Unit Rate (₹ / ${item.unit})`);
      const rateInput = el("input");
      rateInput.type = "number";
      rateInput.name = "rate";
      rateInput.min = "0";
      rateInput.step = "0.01";
      rateInput.value = item.approved_rate !== undefined && item.approved_rate !== null ? String(item.approved_rate) : "0";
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
        const highlightMissing = isMissing && !item.ready_for_python_engine && !isAlreadyApproved;
        const lbl = el("label", highlightMissing ? "field-missing" : "", f.label);
        const inp = el("input");
        inp.type = "number";
        inp.name = f.name;
        inp.min = "0";
        inp.step = "0.001";
        if (!isMissing) inp.value = String(f.value);
        else inp.placeholder = item.ready_for_python_engine ? "Optional / other mode" : "Required if used";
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

      if (isAlreadyApproved) {
        markCardApproved(card, {
          id: item.approved_item_id,
          quantity: item.approved_quantity,
          unit: item.approved_unit || item.unit,
          amount: item.approved_amount,
          measurements_url: item.measurements_url || "",
        });
      }

      card.addEventListener("input", (ev) => {
        card.dataset.userEdited = "1";
        if (ev.target && ev.target.parentElement && ev.target.parentElement.classList.contains("field-missing")) {
          if (String(ev.target.value || "").trim() !== "") {
            ev.target.parentElement.classList.remove("field-missing");
          }
        }
        updateBatchBarCounters();
      });

      card.addEventListener("submit", (e) => {
        e.preventDefault();
        approveSingleCard(card, idx, approveUrl);
      });

      container.appendChild(card);
    });

    if (extraction.engineering_warning) {
      container.appendChild(el("div", "ai-warning", extraction.engineering_warning));
    }
    updateBatchBarCounters();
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
      const approveUrl = extractForm.getAttribute("data-approve-url");
      const approveAllUrl = extractForm.getAttribute("data-approve-all-url");
      const dismissUrl = extractForm.getAttribute("data-dismiss-url");

      const initialEl = document.getElementById("initial-extraction-data");
      if (initialEl && initialEl.value && initialEl.value.trim()) {
        try {
          const parsedInit = JSON.parse(initialEl.value);
          const logIdAttr = initialEl.getAttribute("data-extract-log-id");
          currentExtractLogId = logIdAttr ? Number(logIdAttr) : null;
          renderExtractionCards(parsedInit, approveUrl, approveAllUrl, dismissUrl);
          const st = document.getElementById("extract-status");
          if (st) st.textContent = "Restored latest extracted items. Review or approve remaining items below.";
        } catch (_err) {
          // Ignore invalid cached payload
        }
      }

      extractForm.addEventListener("submit", async (e) => {
        e.preventDefault();
        const textVal = document.getElementById("extract-text").value.trim();
        const status = document.getElementById("extract-status");
        const btn = document.getElementById("extract-btn");
        const url = extractForm.getAttribute("data-extract-url");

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
          currentExtractLogId = data.extract_log_id || null;
          updateUsageBadge(data.usage_today, data.daily_limit);
          renderExtractionCards(data.extraction, approveUrl, approveAllUrl, dismissUrl);
          status.textContent = `Extracted via ${data.model}. Approve one by one or click Approve All Ready Items below.`;
        } catch (_err) {
          status.textContent = "Network error communicating with extraction endpoint.";
        } finally {
          btn.disabled = false;
        }
      });
    }
  });
})();
