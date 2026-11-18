(function () {
  "use strict";
  var KEY = "contabase-theme";
  var root = document.documentElement;

  function stored() {
    try {
      var value = window.localStorage.getItem(KEY);
      return value === "light" || value === "dark" ? value : null;
    } catch (error) {
      return null;
    }
  }

  function preferred() {
    var saved = stored();
    if (saved) return saved;
    return window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
  }

  function apply(theme) {
    if (theme !== "light" && theme !== "dark") return;
    root.classList.toggle("dark", theme === "dark");
    root.setAttribute("data-theme", theme);
    root.style.colorScheme = theme;
  }

  apply(preferred());

  window.addEventListener("message", function (event) {
    if (!event.data || event.data.type !== "contabase-demo-theme") return;
    apply(event.data.theme);
  });

  window.addEventListener("storage", function (event) {
    if (event.key === KEY) apply(event.newValue);
  });
})();
