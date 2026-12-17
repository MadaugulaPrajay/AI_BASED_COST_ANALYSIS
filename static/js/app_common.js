(function () {
  document.addEventListener("DOMContentLoaded", function () {
    // Generic confirm prompt for destructive POST forms (avoids inline onsubmit)
    document.querySelectorAll("form[data-confirm]").forEach(function (form) {
      form.addEventListener("submit", function (e) {
        var msg = form.getAttribute("data-confirm");
        if (msg && !window.confirm(msg)) {
          e.preventDefault();
        }
      });
    });

    // Item form dynamic breakdown toggle (add & edit item forms)
    if (typeof window.initItemForm === "function") {
      if (document.getElementById("add-item-form")) {
        window.initItemForm("add-item-form", "add-item-type", "add-quantity", "add-breakdown-box", "add-unit");
      }
      if (document.getElementById("edit-item-form")) {
        window.initItemForm("edit-item-form", "edit-item-type", "edit-quantity", "edit-breakdown-box", null);
      }
    }

    // Live total built-up area preview on project_form.html
    var floorsInput = document.getElementById("floors-input");
    var areaInput = document.getElementById("area-input");
    var totalPreview = document.getElementById("total-area-preview");
    var formulaPreview = document.getElementById("area-formula-preview");
    if (floorsInput && areaInput && totalPreview && formulaPreview) {
      var updateAreaPreview = function () {
        var floors = parseFloat(floorsInput.value) || 0;
        var area = parseFloat(areaInput.value) || 0;
        totalPreview.textContent = (floors * area).toFixed(2);
        formulaPreview.textContent = area.toFixed(2) + " m² × " + floors + " floor(s)";
      };
      floorsInput.addEventListener("input", updateAreaPreview);
      areaInput.addEventListener("input", updateAreaPreview);
      updateAreaPreview();
    }

    // Custom resource toggle on rate_analysis.html
    var sel = document.getElementById("catalog-res-select");
    var customBox = document.getElementById("custom-res-fields");
    if (sel && customBox) {
      var toggleCustom = function () {
        customBox.style.display = sel.value === "__custom__" ? "" : "none";
      };
      sel.addEventListener("change", toggleCustom);
      toggleCustom();
    }

    // Demo rate toggle on planning.html batch review forms
    document.querySelectorAll("input[data-demo-rates-toggle]").forEach(function (chk) {
      chk.addEventListener("change", function () {
        var form = chk.closest("form");
        if (!form) return;
        form.querySelectorAll("input[data-demo-rate]").forEach(function (rateInput) {
          rateInput.value = chk.checked ? rateInput.getAttribute("data-demo-rate") : "0.00";
        });
      });
    });
  });
})();
