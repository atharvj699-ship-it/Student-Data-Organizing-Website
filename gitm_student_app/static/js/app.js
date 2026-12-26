// GITM Student Information Management -- small progressive enhancements (no inline scripts: CSP-safe).
(function () {
  "use strict";

  // Loading indicator: disable the submit button and show a spinner while a form is sent.
  document.querySelectorAll("form[data-loading]").forEach(function (form) {
    form.addEventListener("submit", function () {
      var button = form.querySelector("button[type=submit]");
      if (!button || button.disabled) { return; }
      var original = button.textContent;
      button.disabled = true;
      button.classList.add("is-loading");
      button.textContent = form.hasAttribute("data-download") ? "Preparing file\u2026" : "Please wait\u2026";
      if (form.hasAttribute("data-download")) {
        // A file download leaves the page in place, so restore the button afterwards.
        setTimeout(function () {
          button.disabled = false;
          button.classList.remove("is-loading");
          button.textContent = original;
        }, 4000);
      }
    });
  });

  // Flash messages fade out after a while (errors stay).
  document.querySelectorAll(".flash-success, .flash-info").forEach(function (el) {
    setTimeout(function () { el.classList.add("flash-hide"); }, 6000);
  });

  // EN No.: upper-case; suggest the admission year from "EN26..." style numbers.
  var en = document.getElementById("en_no");
  var year = document.getElementById("admission_year");
  if (en) {
    en.addEventListener("input", function () {
      en.value = en.value.toUpperCase().replace(/\s+/g, "");
      var m = /^EN(\d{2})/.exec(en.value);
      if (m && year) {
        var candidate = String(2000 + parseInt(m[1], 10));
        if (year.querySelector('option[value="' + candidate + '"]')) { year.value = candidate; }
      }
    });
  }

  // Mobile numbers: keep digits and a leading +
  ["student_mobile", "parent_mobile"].forEach(function (id) {
    var input = document.getElementById(id);
    if (input) {
      input.addEventListener("input", function () {
        input.value = input.value.replace(/[^\d+\s-]/g, "");
      });
    }
  });
})();
