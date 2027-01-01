(function () {
  // Apply persisted light/dark preference immediately (CSP-safe) to minimize paint flash
  try {
    var savedTheme = window.localStorage.getItem("buildcost-theme");
    if (savedTheme === "dark" || savedTheme === "light") {
      document.documentElement.setAttribute("data-theme", savedTheme);
    }
  } catch (e) { /* Storage may be unavailable in private browsing. */ }

  document.addEventListener("DOMContentLoaded", function () {
    // Accessible Light / Dark theme toggle
    var themeToggle = document.getElementById("theme-toggle");
    if (themeToggle) {
      var updateThemeButton = function () {
        var dark = document.documentElement.getAttribute("data-theme") === "dark";
        themeToggle.setAttribute("aria-label", dark ? "Switch to light mode" : "Switch to dark mode");
        themeToggle.setAttribute("aria-pressed", dark ? "true" : "false");
        themeToggle.setAttribute("title", dark ? "Switch to light mode" : "Switch to dark mode");
        var icon = themeToggle.querySelector(".theme-icon");
        if (icon) icon.textContent = dark ? "☀" : "◐";
        var lbl = themeToggle.querySelector(".theme-label");
        if (lbl) lbl.textContent = dark ? "Light" : "Dark";
      };
      themeToggle.addEventListener("click", function () {
        var dark = document.documentElement.getAttribute("data-theme") !== "dark";
        document.documentElement.setAttribute("data-theme", dark ? "dark" : "light");
        try {
          window.localStorage.setItem("buildcost-theme", dark ? "dark" : "light");
        } catch (e) { /* Ignore unavailable storage. */ }
        updateThemeButton();
      });
      updateThemeButton();
    }

    // Responsive navigation drawer toggle (CSP-safe)
    var navToggle = document.getElementById("nav-toggle");
    var mainNav = document.getElementById("main-nav");
    if (navToggle && mainNav) {
      var closeNav = function () {
        mainNav.classList.remove("is-open");
        navToggle.setAttribute("aria-expanded", "false");
      };
      navToggle.addEventListener("click", function () {
        var expanded = mainNav.classList.toggle("is-open");
        navToggle.setAttribute("aria-expanded", expanded ? "true" : "false");
      });
      mainNav.querySelectorAll("a").forEach(function (link) {
        link.addEventListener("click", closeNav);
      });
      document.addEventListener("keydown", function (e) {
        if (e.key === "Escape" && mainNav.classList.contains("is-open")) {
          closeNav();
          navToggle.focus();
        }
      });
      window.addEventListener("resize", function () {
        if (window.innerWidth > 920 && mainNav.classList.contains("is-open")) {
          closeNav();
        }
      });
    }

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

    // Live Security Check & Enter-key routing on unified forgot_password.html
    var recForm = document.getElementById("recovery-unified-form");
    var recIdent = document.getElementById("recovery-identifier");
    var recSendBtn = document.getElementById("send-code-btn");
    var recVerifyBtn = document.getElementById("verify-reset-btn");
    var recCode = document.getElementById("recovery-code");
    var recNewPw = document.getElementById("recovery-new-pw");
    var recConfPw = document.getElementById("recovery-confirm-pw");
    var recList = document.getElementById("recovery-pw-checklist");
    if (recForm && recIdent && recSendBtn) {
      recSendBtn.addEventListener("click", function (e) {
        if (!recIdent.value.trim()) {
          e.preventDefault();
          recIdent.focus();
          recIdent.reportValidity();
        }
      });
      if (recVerifyBtn) {
        [recCode, recNewPw, recConfPw].forEach(function (el) {
          if (!el) return;
          el.addEventListener("keydown", function (e) {
            if (e.key === "Enter") {
              e.preventDefault();
              recVerifyBtn.click();
            }
          });
        });
      }
    }
    if (recNewPw && recConfPw && recList) {
      var updatePwChecklist = function () {
        var pw = recNewPw.value || "";
        var conf = recConfPw.value || "";
        var rules = {
          len: pw.length >= 8,
          case: /[A-Z]/.test(pw) && /[a-z]/.test(pw),
          digit: /[0-9]/.test(pw),
          special: /[^A-Za-z0-9]/.test(pw),
          match: pw.length > 0 && pw === conf,
        };
        Object.keys(rules).forEach(function (key) {
          var item = recList.querySelector('[data-rule="' + key + '"]');
          if (item) item.classList.toggle("is-met", rules[key]);
        });
      };
      recNewPw.addEventListener("input", updatePwChecklist);
      recConfPw.addEventListener("input", updatePwChecklist);
      updatePwChecklist();
    }

    // Account menu dropdown (Profile, Password & Logout)
    var acctBtn = document.getElementById("account-menu-btn");
    var acctDrop = document.getElementById("account-dropdown");
    if (acctBtn && acctDrop) {
      var closeAcct = function () {
        acctDrop.classList.remove("is-open");
        acctBtn.setAttribute("aria-expanded", "false");
      };
      acctBtn.addEventListener("click", function (e) {
        e.stopPropagation();
        var open = acctDrop.classList.toggle("is-open");
        acctBtn.setAttribute("aria-expanded", open ? "true" : "false");
      });
      document.addEventListener("click", function (e) {
        if (!acctDrop.contains(e.target) && e.target !== acctBtn) {
          closeAcct();
        }
      });
      document.addEventListener("keydown", function (e) {
        if (e.key === "Escape" && acctDrop.classList.contains("is-open")) {
          closeAcct();
          acctBtn.focus();
        }
      });
    }

    // Loading state feedback on forms and heavy workflow actions
    document.querySelectorAll("form[data-loading-form]").forEach(function (frm) {
      frm.addEventListener("submit", function () {
        if (typeof frm.checkValidity === "function" && !frm.checkValidity()) return;
        var btn = frm.querySelector('button[type="submit"]');
        if (btn && !btn.classList.contains("is-loading")) {
          btn.classList.add("is-loading");
          btn.setAttribute("data-orig-text", btn.textContent);
          btn.textContent = frm.getAttribute("data-loading-form") || "Processing...";
        }
      });
    });

    // Live dashboard project filter (CSP-safe)
    var projFilter = document.getElementById("project-filter");
    var projGrid = document.getElementById("project-grid");
    var projCountLbl = document.getElementById("project-visible-count");
    if (projFilter && projGrid) {
      var filterCards = function () {
        var q = (projFilter.value || "").trim().toLowerCase();
        var cards = projGrid.querySelectorAll(".project-card[data-search]");
        var shown = 0;
        cards.forEach(function (card) {
          var hay = card.getAttribute("data-search") || "";
          var match = !q || hay.indexOf(q) !== -1;
          card.style.display = match ? "" : "none";
          if (match) shown += 1;
        });
        if (projCountLbl) {
          projCountLbl.textContent = q ? shown + " of " + cards.length + " project(s)" : cards.length + " project(s)";
        }
      };
      projFilter.addEventListener("input", filterCards);
    }
  });
})();
