(function () {
  "use strict";

  /*
   * Shows the public star count of the ContaBase repository in the header
   * GitHub button.
   *
   * The page never talks to GitHub: it reads a same-origin snapshot at
   * /github.json, refreshed daily by the "GitHub stars snapshot" workflow.
   * If the snapshot is missing or invalid, the badge stays hidden and the
   * button keeps working.
   */

  var site = window.ContaBaseSite || {
    starsManifest: "/github.json"
  };

  function formatCount(value) {
    if (typeof value !== "number" || !isFinite(value) || value < 0) return "";
    var count = Math.round(value);
    try {
      return new Intl.NumberFormat("pt-BR").format(count);
    } catch (error) {
      return String(count);
    }
  }

  function isValidSnapshot(data) {
    return !!data &&
      typeof data === "object" &&
      data.schema_version === 1 &&
      typeof data.stars === "number" &&
      isFinite(data.stars) &&
      data.stars >= 0;
  }

  function render(count) {
    var label = formatCount(count);
    if (!label) return;
    var badges = document.querySelectorAll("[data-github-stars]");
    for (var i = 0; i < badges.length; i += 1) {
      var badge = badges[i];
      var value = badge.querySelector("[data-github-stars-count]");
      if (value) value.textContent = label;
      badge.hidden = false;
    }
    var suffix = Math.round(count) === 1 ? "estrela" : "estrelas";
    var links = document.querySelectorAll("[data-github-link]");
    for (var j = 0; j < links.length; j += 1) {
      links[j].setAttribute("aria-label", "GitHub: " + label + " " + suffix);
    }
  }

  function init() {
    if (!document.querySelectorAll("[data-github-stars]").length) return;

    fetch(site.starsManifest || "/github.json", {
      cache: "no-cache",
      credentials: "same-origin",
      headers: { Accept: "application/json" }
    })
      .then(function (response) {
        if (!response.ok) throw new Error("HTTP " + response.status);
        return response.json();
      })
      .then(function (data) {
        if (!isValidSnapshot(data)) throw new Error("Snapshot de estrelas inválido.");
        render(data.stars);
      })
      .catch(function () {
        // Keep the badge hidden; the GitHub link still works.
      });
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }

  window.ContaBaseStars = {
    formatCount: formatCount,
    isValidSnapshot: isValidSnapshot
  };
})();
