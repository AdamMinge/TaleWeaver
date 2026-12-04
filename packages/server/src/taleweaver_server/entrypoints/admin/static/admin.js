// The admin panel's only script of our own: light or dark, remembered in this browser.
// It runs in <head> so the page never flashes the wrong theme, then wires the toggle.
(function () {
  "use strict";
  var KEY = "tw-admin-theme";

  function saved() {
    try {
      return window.localStorage.getItem(KEY);
    } catch (e) {
      return null; // storage blocked: follow the system
    }
  }

  function preferred() {
    var theme = saved();
    if (theme === "light" || theme === "dark") {
      return theme;
    }
    return window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches
      ? "dark"
      : "light";
  }

  function apply(theme) {
    document.documentElement.setAttribute("data-bs-theme", theme);
  }

  apply(preferred());

  document.addEventListener("DOMContentLoaded", function () {
    var button = document.getElementById("theme-toggle");
    if (!button) {
      return;
    }
    button.addEventListener("click", function () {
      var next = document.documentElement.getAttribute("data-bs-theme") === "dark" ? "light" : "dark";
      apply(next);
      try {
        window.localStorage.setItem(KEY, next);
      } catch (e) {
        // not remembered: fine
      }
    });
  });
})();
