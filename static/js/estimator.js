function syncMethodPanes() {
  const selectors = document.querySelectorAll("[data-method-toggle]");
  selectors.forEach((select) => {
    const targetGroup = select.getAttribute("data-method-toggle");
    const panes = document.querySelectorAll(`[data-pane-group="${targetGroup}"]`);

    function update() {
      const active = select.value;
      panes.forEach((pane) => {
        const allowed = pane.getAttribute("data-pane-values").split(",");
        const visible = allowed.includes(active);
        pane.style.display = visible ? "" : "none";
        pane.querySelectorAll("input, select, textarea").forEach((el) => {
          el.disabled = !visible;
        });
      });
    }

    select.addEventListener("change", update);
    update();
  });
}

function addOpeningRow(containerId) {
  const container = document.getElementById(containerId);
  if (!container) return;
  const row = document.createElement("div");
  row.className = "opening-row";
  row.innerHTML = `
    <label>Label<input name="opening_label[]" placeholder="e.g. Window W1"></label>
    <label>Nos<input type="number" name="opening_nos[]" min="0" step="0.01" value="1"></label>
    <label>Width / L (m)<input type="number" name="opening_width[]" min="0" step="0.001" placeholder="m"></label>
    <label>Height / B (m)<input type="number" name="opening_height[]" min="0" step="0.001" placeholder="m"></label>
    <button type="button" class="button danger-outline" data-remove-row>Remove</button>
  `;
  container.appendChild(row);
}

document.addEventListener("DOMContentLoaded", () => {
  syncMethodPanes();
  document.addEventListener("click", (e) => {
    const addBtn = e.target.closest("[data-add-opening]");
    if (addBtn) {
      addOpeningRow(addBtn.getAttribute("data-add-opening"));
      return;
    }
    const rmBtn = e.target.closest("[data-remove-row]");
    if (rmBtn && rmBtn.parentElement) {
      rmBtn.parentElement.remove();
    }
  });
});
