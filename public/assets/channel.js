(function () {
  "use strict";

  var site = window.ContaBaseSite || {
    betaManifest: "/channels/beta.json"
  };
  var pending = null;

  function isBetaTag(value) {
    return typeof value === "string" && /^v\d+\.\d+\.\d+-beta\.\d+$/.test(value);
  }

  function formatDate(value) {
    if (!value) return "sem data de publicação";
    var date = new Date(value);
    if (isNaN(date.getTime())) return "sem data de publicação";
    return new Intl.DateTimeFormat("pt-BR", {
      day: "2-digit",
      month: "2-digit",
      year: "numeric",
      timeZone: "UTC"
    }).format(date);
  }

  function validate(manifest) {
    if (!manifest || typeof manifest !== "object") {
      throw new Error("Manifesto Beta inválido.");
    }
    if (manifest.schema_version !== 1) {
      throw new Error("Schema do manifesto Beta inválido.");
    }
    if (manifest.channel !== "beta" || manifest.release_type !== "beta") {
      throw new Error("O manifesto não pertence ao canal Beta.");
    }
    if (!isBetaTag(manifest.version)) {
      throw new Error("Versão Beta inválida no manifesto.");
    }
    return manifest;
  }

  function installerContractsPublished(version) {
    var minimum = /^(?:v)(\d+)\.(\d+)\.(\d+)-beta\.(\d+)$/.exec(site.installerContractsFrom || "");
    var actual = /^(?:v)(\d+)\.(\d+)\.(\d+)-beta\.(\d+)$/.exec(version || "");
    if (!minimum || !actual) return false;
    for (var i = 1; i <= 4; i += 1) {
      if (Number(actual[i]) !== Number(minimum[i])) return Number(actual[i]) > Number(minimum[i]);
    }
    return true;
  }

  function load() {
    if (pending) return pending;
    pending = fetch(site.betaManifest || "/channels/beta.json", {
      cache: "no-store",
      credentials: "same-origin"
    })
      .then(function (response) {
        if (!response.ok) throw new Error("HTTP " + response.status);
        return response.json();
      })
      .then(function (manifest) {
        validate(manifest);
        return {
          manifest: manifest,
          version: manifest.version,
          displayName: typeof manifest.display_name === "string" && manifest.display_name.trim()
            ? manifest.display_name.trim()
            : "Beta",
          nextDisplayName: typeof manifest.next_display_name === "string" && manifest.next_display_name.trim()
            ? manifest.next_display_name.trim()
            : "próxima versão",
          dateLabel: formatDate(manifest.published_at)
        };
      });
    return pending;
  }

  window.ContaBaseChannel = {
    load: load,
    isBetaTag: isBetaTag,
    formatDate: formatDate,
    installerContractsPublished: installerContractsPublished
  };
})();
