function initItemForm(formId, typeSelectId, quantityInputId, breakdownBoxId, unitSelectId) {
  const form = document.getElementById(formId);
  const typeSelect = document.getElementById(typeSelectId);
  const qtyInput = document.getElementById(quantityInputId);
  const breakdownBox = document.getElementById(breakdownBoxId);
  const unitSelect = unitSelectId ? document.getElementById(unitSelectId) : null;
  if (!form || !typeSelect || !qtyInput || !breakdownBox) return;

  const dimInputs = Array.from(form.querySelectorAll(".dim-input"));

  function syncQuantityFromDimensions() {
    if (typeSelect.value !== "Measured") {
      qtyInput.readOnly = false;
      return;
    }
    const vals = dimInputs.map((i) => i.value.trim());
    const hasAny = vals.some((v) => v !== "");
    if (!hasAny) {
      qtyInput.readOnly = false;
      return;
    }
    const nos = vals[0] === "" ? 1 : parseFloat(vals[0]);
    let product = isNaN(nos) ? 0 : nos;
    for (let i = 1; i < vals.length; i++) {
      if (vals[i] !== "") {
        const d = parseFloat(vals[i]);
        product *= isNaN(d) ? 0 : d;
      }
    }
    qtyInput.value = product.toFixed(4);
    qtyInput.readOnly = true;
  }

  function updateBreakdownState() {
    const isMeasured = typeSelect.value === "Measured";
    breakdownBox.style.opacity = isMeasured ? "1" : "0.55";
    dimInputs.forEach((inp) => {
      inp.disabled = !isMeasured;
      if (!isMeasured) inp.value = "";
    });
    if (typeSelect.value === "Lump-Sum") {
      if (unitSelect) unitSelect.value = "LS";
      if (!qtyInput.value) qtyInput.value = "1";
    }
    syncQuantityFromDimensions();
  }

  typeSelect.addEventListener("change", updateBreakdownState);
  dimInputs.forEach((inp) => inp.addEventListener("input", syncQuantityFromDimensions));
  updateBreakdownState();
}
