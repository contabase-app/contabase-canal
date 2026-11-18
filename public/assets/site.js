(function () {
  var root = document.documentElement;
  var site = window.ContaBaseSite || { activeOrigin: "https://contabase.pages.dev" };

  function currentTheme() {
    return root.getAttribute("data-theme") === "dark" ? "dark" : "light";
  }

  function syncThemeButton() {
    var button = document.querySelector("[data-theme-toggle]");
    if (!button) return;
    var dark = currentTheme() === "dark";
    button.setAttribute("aria-label", dark ? "Ativar tema claro" : "Ativar tema escuro");
    button.setAttribute("aria-pressed", dark ? "true" : "false");
  }

  function hasStoredTheme() {
    try {
      var value = window.localStorage.getItem("contabase-theme");
      return value === "light" || value === "dark";
    } catch (error) {
      return false;
    }
  }

  function applyTheme(theme, persist) {
    if (theme !== "light" && theme !== "dark") return;
    root.setAttribute("data-theme", theme);
    if (persist) {
      try {
        window.localStorage.setItem("contabase-theme", theme);
      } catch (error) {
        // The theme still applies for this page view when storage is unavailable.
      }
    }
    syncThemeButton();
  }

  window.ContaBaseTheme = {
    get: currentTheme,
    set: function (theme) {
      applyTheme(theme, true);
    }
  };

  var themeButton = document.querySelector("[data-theme-toggle]");
  if (themeButton) {
    syncThemeButton();
    themeButton.addEventListener("click", function () {
      applyTheme(currentTheme() === "dark" ? "light" : "dark", true);
    });
  }

  if (window.matchMedia) {
    var colorScheme = window.matchMedia("(prefers-color-scheme: dark)");
    var followSystem = function (event) {
      if (hasStoredTheme()) return;
      applyTheme(event.matches ? "dark" : "light", false);
    };
    if (colorScheme.addEventListener) colorScheme.addEventListener("change", followSystem);
    else if (colorScheme.addListener) colorScheme.addListener(followSystem);
  }

  var siteHeader = document.querySelector(".site-header");
  if (siteHeader) {
    var headerTicking = false;
    var syncHeader = function () {
      siteHeader.classList.toggle("is-scrolled", window.scrollY > 8);
      headerTicking = false;
    };
    window.addEventListener("scroll", function () {
      if (headerTicking) return;
      headerTicking = true;
      window.requestAnimationFrame(syncHeader);
    }, { passive: true });
    syncHeader();
  }

  function setCopyFeedback(button, label, message) {
    var labelEl = button.querySelector("[data-copy-label]");
    var statusEl = button.querySelector("[data-copy-status]");
    var box = button.closest(".code-block, .cmd");
    if (labelEl) labelEl.textContent = label;
    if (statusEl) statusEl.textContent = message;
    button.classList.add("is-copied");
    if (box) box.classList.add("is-copied");
    window.setTimeout(function () {
      if (labelEl) labelEl.textContent = "Copiar";
      if (statusEl) statusEl.textContent = "";
      button.classList.remove("is-copied");
      if (box) box.classList.remove("is-copied");
    }, 2200);
  }

  function fallbackCopy(text) {
    var helper = document.createElement("textarea");
    helper.className = "clipboard-helper";
    helper.value = text;
    helper.setAttribute("readonly", "");
    document.body.appendChild(helper);
    helper.select();
    var ok = false;
    try {
      ok = document.execCommand("copy");
    } catch (error) {
      ok = false;
    }
    document.body.removeChild(helper);
    return ok;
  }

  document.addEventListener("click", function (event) {
    var button = event.target.closest("[data-copy-target]");
    if (!button || button.disabled) return;
    var target = document.getElementById(button.getAttribute("data-copy-target"));
    if (!target) return;
    var text = target.textContent.trim();
    if (!text) return;

    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(function () {
        setCopyFeedback(button, "Copiado", "Comando copiado.");
      }, function () {
        var ok = fallbackCopy(text);
        setCopyFeedback(button, ok ? "Copiado" : "Falhou", ok ? "Comando copiado." : "Não foi possível copiar.");
      });
      return;
    }

    var copied = fallbackCopy(text);
    setCopyFeedback(button, copied ? "Copiado" : "Falhou", copied ? "Comando copiado." : "Não foi possível copiar.");
  });

  var mobileMenu = document.querySelector("[data-mobile-menu]");
  if (mobileMenu) {
    mobileMenu.addEventListener("click", function (event) {
      if (event.target.closest("a")) mobileMenu.removeAttribute("open");
    });
    mobileMenu.addEventListener("keydown", function (event) {
      if (event.key !== "Escape" || !mobileMenu.open) return;
      mobileMenu.removeAttribute("open");
      var summary = mobileMenu.querySelector("summary");
      if (summary) summary.focus();
    });
  }

  var versionNodes = document.querySelectorAll("[data-beta-version]");
  var tagNodes = document.querySelectorAll("[data-beta-tag]");
  var dateNodes = document.querySelectorAll("[data-beta-date]");
  var betaNameNodes = document.querySelectorAll("[data-beta-name]");
  var betaTabMetaNodes = document.querySelectorAll("[data-beta-tab-meta]");
  var statusNodes = document.querySelectorAll("[data-beta-status]");
  var statusTextNodes = document.querySelectorAll("[data-beta-status-text]");
  var pinnedBlock = document.querySelector("[data-beta-pinned]");
  var pinnedCode = document.getElementById("cmd-pinned");
  var pinnedCopy = document.querySelector('[data-copy-target="cmd-pinned"]');
  var tagScriptLinks = document.querySelectorAll("[data-tag-script]");
  var tagReleaseLinks = document.querySelectorAll("[data-tag-release]");
  var tagChecksumLinks = document.querySelectorAll("[data-tag-checksums]");

  function setBetaState(text, state) {
    statusNodes.forEach(function (node) {
      node.setAttribute("data-state", state);
    });
    statusTextNodes.forEach(function (node) {
      node.textContent = text;
    });
  }

  function formatReleaseDate(value) {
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

  function setTagLinks(version) {
    tagScriptLinks.forEach(function (link) {
      link.href = "https://raw.githubusercontent.com/contabase-app/contabase/" + version + "/scripts/install.sh";
    });
    tagReleaseLinks.forEach(function (link) {
      link.href = "https://github.com/contabase-app/contabase/releases/tag/" + version;
    });
    tagChecksumLinks.forEach(function (link) {
      link.href = "https://github.com/contabase-app/contabase/releases/download/" + version + "/checksums.txt";
    });
  }

  function resetTagLinks() {
    tagScriptLinks.forEach(function (link) {
      link.href = "https://github.com/contabase-app/contabase/releases";
    });
    tagReleaseLinks.forEach(function (link) {
      link.href = "https://github.com/contabase-app/contabase/releases";
    });
    tagChecksumLinks.forEach(function (link) {
      link.href = "https://github.com/contabase-app/contabase/releases";
    });
  }

  function setBetaUnavailable() {
    versionNodes.forEach(function (node) {
      node.textContent = "indisponível";
    });
    dateNodes.forEach(function (node) {
      node.textContent = "data indisponível";
    });
    betaNameNodes.forEach(function (node) {
      node.textContent = "Beta";
    });
    betaTabMetaNodes.forEach(function (node) {
      node.textContent = "indisponível";
    });
    setBetaState("Não foi possível validar o canal Beta agora. Consulte as Releases para ver a versão publicada.", "error");
    if (pinnedBlock) pinnedBlock.hidden = true;
    if (pinnedCopy) pinnedCopy.disabled = true;
    resetTagLinks();
  }

  if (versionNodes.length || pinnedBlock) {
    if (!window.ContaBaseChannel) {
      setBetaUnavailable();
    } else {
      window.ContaBaseChannel.load()
        .then(function (result) {
          var version = result.version;
          var dateLabel = result.dateLabel;
          versionNodes.forEach(function (node) {
            node.textContent = version;
          });
          tagNodes.forEach(function (node) {
            node.textContent = version;
          });
          dateNodes.forEach(function (node) {
            node.textContent = dateLabel;
          });
          betaNameNodes.forEach(function (node) {
            node.textContent = result.displayName;
          });
          betaTabMetaNodes.forEach(function (node) {
            node.textContent = version + " · " + dateLabel;
          });
          setBetaState("Canal consultado agora.", "ready");
          if (pinnedBlock) pinnedBlock.hidden = false;
          if (pinnedCode) {
            pinnedCode.textContent = "curl -fsSLo /tmp/contabase-install.sh " + site.activeOrigin +
              "/beta/install.sh && CONTABASE_VERSION=" + version + " bash /tmp/contabase-install.sh";
          }
          if (pinnedCopy) pinnedCopy.disabled = false;
          setTagLinks(version);
        })
        .catch(setBetaUnavailable);
    }
  }

  var stableVersionNodes = document.querySelectorAll("[data-stable-version]");
  var stableDateNodes = document.querySelectorAll("[data-stable-date]");
  var stableNameNodes = document.querySelectorAll("[data-stable-name]");
  var stableStatusNodes = document.querySelectorAll("[data-stable-status]");
  var stableHeroStatusNodes = document.querySelectorAll("[data-stable-hero-status]");
  var stableTabMetaNodes = document.querySelectorAll("[data-stable-tab-meta]");
  var stableSoon = document.querySelector("[data-stable-soon]");
  var stableReady = document.querySelector("[data-stable-ready]");
  var stableCode = document.getElementById("cmd-stable");
  var stableCopy = document.querySelector('[data-copy-target="cmd-stable"]');
  var stableReleaseLinks = document.querySelectorAll("[data-stable-release]");

  function isStableTag(value) {
    return typeof value === "string" && /^v\d+\.\d+\.\d+$/.test(value);
  }

  if (stableVersionNodes.length || stableNameNodes.length || stableHeroStatusNodes.length || stableSoon || stableReady) {
    fetch(site.stableManifest || "/channels/stable.json", { cache: "no-store", credentials: "same-origin" })
      .then(function (response) {
        if (!response.ok) throw new Error("HTTP " + response.status);
        return response.json();
      })
      .then(function (manifest) {
        if (!manifest || manifest.schema_version !== 1 || manifest.channel !== "stable" || manifest.release_type !== "stable") {
          throw new Error("Manifesto Stable inválido.");
        }
        var version = manifest && manifest.version;
        var dateLabel = formatReleaseDate(manifest && manifest.published_at);
        if (isStableTag(version)) {
          stableVersionNodes.forEach(function (node) {
            node.textContent = version;
          });
          stableDateNodes.forEach(function (node) {
            node.textContent = dateLabel;
          });
          stableNameNodes.forEach(function (node) {
            node.textContent = typeof manifest.display_name === "string" && manifest.display_name.trim()
              ? manifest.display_name.trim()
              : "Stable";
          });
          stableTabMetaNodes.forEach(function (node) {
            node.textContent = version + " · " + dateLabel;
          });
          stableStatusNodes.forEach(function (node) {
            node.textContent = "Canal Stable publicado.";
          });
          stableHeroStatusNodes.forEach(function (node) {
            node.textContent = "Stable publicada. Os canais Beta e Stable estão disponíveis.";
          });
          if (stableSoon) stableSoon.hidden = true;
          if (stableReady) stableReady.hidden = false;
          if (stableCode) {
            stableCode.textContent = "curl -fsSLo /tmp/contabase-install.sh " + site.activeOrigin + "/install.sh && CONTABASE_VERSION=" + version + " bash /tmp/contabase-install.sh";
          }
          if (stableCopy) stableCopy.disabled = false;
          stableReleaseLinks.forEach(function (link) {
            link.href = "https://github.com/contabase-app/contabase/releases/tag/" + version;
          });
          return;
        }
        stableVersionNodes.forEach(function (node) {
          node.textContent = "em preparação";
        });
        stableDateNodes.forEach(function (node) {
          node.textContent = "sem data de publicação";
        });
        stableNameNodes.forEach(function (node) {
          node.textContent = typeof manifest.display_name === "string" && manifest.display_name.trim()
            ? manifest.display_name.trim()
            : "Stable";
        });
        stableTabMetaNodes.forEach(function (node) {
          node.textContent = "Em preparação";
        });
        stableStatusNodes.forEach(function (node) {
          node.textContent = "Canal Stable ainda não publicado.";
        });
        stableHeroStatusNodes.forEach(function (node) {
          node.textContent = "Canal Beta público. Ainda não existe release Stable pública.";
        });
        if (stableSoon) stableSoon.hidden = false;
        if (stableReady) stableReady.hidden = true;
      })
      .catch(function () {
        stableVersionNodes.forEach(function (node) {
          node.textContent = "indisponível";
        });
        stableDateNodes.forEach(function (node) {
          node.textContent = "não foi possível consultar";
        });
        stableNameNodes.forEach(function (node) {
          node.textContent = "Stable";
        });
        stableTabMetaNodes.forEach(function (node) {
          node.textContent = "indisponível";
        });
        stableStatusNodes.forEach(function (node) {
          node.textContent = "Não foi possível consultar o canal Stable agora. Consulte as Releases.";
        });
        stableHeroStatusNodes.forEach(function (node) {
          node.textContent = "Não foi possível consultar o canal Stable agora. Consulte as Releases.";
        });
        if (stableSoon) stableSoon.hidden = false;
        if (stableReady) stableReady.hidden = true;
      });
  }

  var bootstrapCode = document.getElementById("bootstrap-code");
  if (bootstrapCode) {
    var bootstrapStatus = document.querySelector("[data-bootstrap-status]");
    var bootstrapStatusText = document.querySelector("[data-bootstrap-status-text]");
    var bootstrapPanel = bootstrapCode.closest("[data-bootstrap-panel]");
    if (bootstrapPanel) bootstrapPanel.setAttribute("aria-busy", "true");

    function setBootstrapError(message) {
      bootstrapCode.textContent = message;
      if (bootstrapStatus) bootstrapStatus.classList.add("is-error");
      if (bootstrapStatusText) bootstrapStatusText.textContent = "Falha ao carregar o texto.";
      if (bootstrapPanel) bootstrapPanel.setAttribute("aria-busy", "false");
    }

    fetch("/beta/install.sh", { cache: "no-store", credentials: "same-origin" })
      .then(function (response) {
        if (!response.ok) throw new Error("HTTP " + response.status);
        return response.text();
      })
      .then(function (text) {
        if (!text.trim()) throw new Error("Arquivo vazio.");
        bootstrapCode.textContent = text;
        bootstrapCode.setAttribute("aria-busy", "false");
        if (bootstrapStatus) bootstrapStatus.classList.remove("is-error");
        if (bootstrapStatusText) {
          bootstrapStatusText.textContent = "Texto carregado. O arquivo não é executado nesta página.";
        }
        if (bootstrapPanel) bootstrapPanel.setAttribute("aria-busy", "false");
      })
      .catch(function () {
        setBootstrapError("Não foi possível carregar o bootstrap agora.\n\nAbra o arquivo original em " + site.activeOrigin + "/beta/install.sh");
      });
  }

  var year = document.getElementById("year");
  if (year) year.textContent = new Date().getFullYear();
})();
