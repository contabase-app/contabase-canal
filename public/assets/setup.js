(function () {
  "use strict";

  var site = window.ContaBaseSite || {
    activeOrigin: "https://contabase.pages.dev"
  };
  var channel = window.ContaBaseChannel;
  var beta = null;
  var betaLoaded = false;
  var betaFailed = false;

  function all(selector, root) {
    return Array.prototype.slice.call((root || document).querySelectorAll(selector));
  }

  function byId(id) {
    return document.getElementById(id);
  }

  function setText(selector, text) {
    all(selector).forEach(function (node) {
      node.textContent = text;
    });
  }

  function setHidden(selector, hidden) {
    all(selector).forEach(function (node) {
      node.hidden = hidden;
    });
  }

  function copyButtonFor(targetId) {
    return document.querySelector('[data-copy-target="' + targetId + '"]');
  }

  function setCopyEnabled(targetId, enabled) {
    var button = copyButtonFor(targetId);
    if (!button) return;
    button.disabled = !enabled;
    button.setAttribute("aria-disabled", enabled ? "false" : "true");
  }

  function setBlockCopyEnabled(block, enabled) {
    all(".copy-button", block).forEach(function (button) {
      button.disabled = !enabled;
      button.setAttribute("aria-disabled", enabled ? "false" : "true");
    });
  }

  function isPrivateIPv4(value) {
    var match = /^(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})$/.exec(String(value || "").trim());
    if (!match) return false;
    var octets = match.slice(1).map(function (part) { return Number(part); });
    if (octets.some(function (part) { return part < 0 || part > 255; })) return false;
    if (octets[0] === 10) return true;
    if (octets[0] === 172 && octets[1] >= 16 && octets[1] <= 31) return true;
    if (octets[0] === 192 && octets[1] === 168) return true;
    return false;
  }

  function isValidPort(value) {
    var text = String(value || "").trim();
    if (!/^\d{1,5}$/.test(text)) return false;
    var port = Number(text);
    return port >= 1 && port <= 65535;
  }

  function isValidDomain(value) {
    var domain = String(value || "").trim().toLowerCase();
    if (!domain || domain.length > 253) return false;
    if (domain.indexOf(".") === -1) return false;
    if (/^\d{1,3}(?:\.\d{1,3}){3}$/.test(domain)) return false;
    if (domain === "localhost" || domain.endsWith(".local")) return false;
    var labels = domain.split(".");
    if (labels.length < 2) return false;
    if (!labels.every(function (label) {
      return /^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$/.test(label);
    })) return false;
    var tld = labels[labels.length - 1];
    return /^[a-z]{2,63}$/.test(tld) || /^xn--[a-z0-9-]{2,59}$/.test(tld);
  }

  function parsePrivateCidr(value) {
    var text = String(value || "").trim();
    var parts = text.split("/");
    if (parts.length > 2) return null;
    var ip = parts[0];
    var prefix = parts.length === 2 ? Number(parts[1]) : 32;
    if (!/^\d{1,3}(?:\.\d{1,3}){3}$/.test(ip)) return null;
    if (!/^\d{1,2}$/.test(String(prefix)) || prefix < 24 || prefix > 32) return null;
    if (!isPrivateIPv4(ip)) return null;
    var octets = ip.split(".").map(Number);
    var mask = (0xffffffff << (32 - prefix)) >>> 0;
    var address = ((octets[0] << 24) | (octets[1] << 16) | (octets[2] << 8) | octets[3]) >>> 0;
    var network = (address & mask) >>> 0;
    var normalized = [
      (network >>> 24) & 255,
      (network >>> 16) & 255,
      (network >>> 8) & 255,
      network & 255
    ].join(".");
    return normalized + "/" + prefix;
  }

  function mode() {
    var checked = document.querySelector("[data-setup-mode]:checked");
    return checked ? checked.value : "local";
  }

  function fieldValue(selector) {
    var field = document.querySelector(selector);
    return field ? field.value.trim() : "";
  }

  function syncFields() {
    var current = mode();
    var topology = fieldValue("[data-setup-topology]");
    setHidden('[data-field="port"]', current === "proxy");
    setHidden('[data-field="lan-ip"]', current !== "lan");
    setHidden('[data-field="domain"]', current !== "proxy");
    setHidden('[data-field="proxy-port"]', current !== "proxy");
    setHidden('[data-field="topology"]', current !== "proxy");
    setHidden('[data-field="server-ip"]', current !== "proxy" || topology !== "other-host");
    setHidden('[data-field="proxy-cidr"]', current !== "proxy" || topology !== "other-host");
    setHidden("[data-setup-topology-warning]", current !== "proxy" || topology !== "container");
  }

  function readConfig() {
    return {
      mode: mode(),
      port: fieldValue("[data-setup-port]"),
      lanIp: fieldValue("[data-setup-lan-ip]"),
      domain: fieldValue("[data-setup-domain]").toLowerCase(),
      proxyPort: fieldValue("[data-setup-proxy-port]"),
      topology: fieldValue("[data-setup-topology]") || "same-host",
      serverIp: fieldValue("[data-setup-server-ip]"),
      proxyCidr: fieldValue("[data-setup-proxy-cidr]")
    };
  }

  function addError(errors, field, message) {
    errors.push({ field: field, message: message });
  }

  function validate(raw) {
    var errors = [];
    if (raw.mode === "proxy") {
      if (!isValidPort(raw.proxyPort)) {
        addError(errors, "proxy-port", "Informe uma porta de host válida entre 1 e 65535.");
      }
      if (!isValidDomain(raw.domain)) {
        addError(errors, "domain", "Informe um domínio HTTPS válido, sem protocolo, caminho ou IP.");
      }
      if (raw.topology === "other-host") {
        if (!isPrivateIPv4(raw.serverIp)) {
          addError(errors, "server-ip", "Informe o IPv4 privado RFC1918 deste servidor.");
        }
        if (!parsePrivateCidr(raw.proxyCidr)) {
          addError(errors, "proxy-cidr", "Use um IPv4 privado em CIDR /24 a /32, sem 0.0.0.0/0.");
        }
      }
      if (raw.topology === "container") {
        addError(errors, "topology", "Proxy em outro container exige rede Docker compartilhada e configuração manual de TRUSTED_PROXIES.");
      }
    } else if (!isValidPort(raw.port)) {
      addError(errors, "port", "Informe uma porta de host válida entre 1 e 65535.");
    }

    if (raw.mode === "lan" && !isPrivateIPv4(raw.lanIp)) {
      addError(errors, "lan-ip", "A LAN exige um IPv4 privado RFC1918, nunca um IP público.");
    }

    return errors;
  }

  function build(raw) {
    var port = Number(raw.port);
    var proxyPort = Number(raw.proxyPort);
    if (raw.mode === "local") {
      return {
        bind: "127.0.0.1",
        port: port,
        baseUrl: "http://localhost:" + port,
        allowedHosts: "localhost,127.0.0.1,::1",
        accessMode: "local-docker",
        trustedProxies: "",
        firstAccess: "http://localhost:" + port + "/setup",
        health: "http://127.0.0.1:" + port + "/health",
        note: "Acesso somente pelo próprio servidor, via loopback."
      };
    }
    if (raw.mode === "lan") {
      return {
        bind: raw.lanIp,
        port: port,
        baseUrl: "http://" + raw.lanIp + ":" + port,
        allowedHosts: raw.lanIp,
        accessMode: "lan",
        trustedProxies: "",
        firstAccess: "http://" + raw.lanIp + ":" + port + "/setup",
        health: "http://" + raw.lanIp + ":" + port + "/health",
        note: "Acesso HTTP apenas pela rede privada. Não use IP público em modo LAN."
      };
    }
    if (raw.topology === "same-host") {
      return {
        bind: "127.0.0.1",
        port: proxyPort,
        baseUrl: "https://" + raw.domain,
        allowedHosts: raw.domain,
        accessMode: "proxy",
        trustedProxies: "127.0.0.1/32",
        firstAccess: "https://" + raw.domain + "/setup",
        health: "http://127.0.0.1:" + proxyPort + "/health",
        note: "O proxy no mesmo host alcança o ContaBase pelo loopback."
      };
    }
    if (raw.topology === "other-host") {
      return {
        bind: raw.serverIp,
        port: proxyPort,
        baseUrl: "https://" + raw.domain,
        allowedHosts: raw.domain,
        accessMode: "proxy",
        trustedProxies: parsePrivateCidr(raw.proxyCidr),
        firstAccess: "https://" + raw.domain + "/setup",
        health: "http://" + raw.serverIp + ":" + proxyPort + "/health",
        note: "A porta está publicada no IP privado do servidor. Restrinja o firewall ao IP do proxy."
      };
    }
    return null;
  }

  function composeText(config) {
    var version = beta ? beta.version : "vX.Y.Z";
    var lines = [
      "# ContaBase " + (beta ? beta.version : "(versão pendente)") + ": Compose manual gerado em /setup.",
      "# Use uma tag fixa. Não troque por latest.",
      "services:",
      "  contabase:",
      "    image: ghcr.io/contabase-app/contabase:" + version,
      "    container_name: contabase",
      "    restart: unless-stopped",
      "    env_file:",
      "      - .env.docker",
      "    ports:",
      '      - "' + config.bind + ":" + config.port + ':8080"',
      "    volumes:",
      "      - ./data:/app/data"
    ];
    if (config.accessMode === "proxy" && config.bind !== "127.0.0.1") {
      lines.splice(1, 0, "# A porta está publicada em um IP privado; restrinja o firewall ao proxy.");
    }
    lines.push("# SQLite, WAL, uploads e backups ficam em ./data.");
    return lines.join("\n");
  }

  function envText(config) {
    return [
      "APP_ENV=production",
      "APP_DEBUG=false",
      "PORT=8080",
      "DATABASE_URL=file:/app/data/contabase.db",
      "DATA_DIR=/app/data",
      "DB_FILE=/app/data/contabase.db",
      "UPLOADS_DIR=/app/data/uploads",
      "CONTABASE_TIMEZONE=America/Sao_Paulo",
      "APP_BASE_URL=" + config.baseUrl,
      "ALLOWED_HOSTS=" + config.allowedHosts,
      "CONTABASE_ACCESS_MODE=" + config.accessMode,
      "TRUSTED_PROXIES=" + config.trustedProxies,
      "CONTABASE_FEATURE_INVESTMENTS=false",
      "CONTABASE_SETUP_TOKEN=__PREENCHA_LOCALMENTE__",
      "AUTH_ENCRYPTION_KEY=__PREENCHA_LOCALMENTE__",
      "SECURITY_MASTER_KEY=__PREENCHA_LOCALMENTE__"
    ].join("\n");
  }

  function fieldSelector(name) {
    return '[data-field="' + name + '"]';
  }

  function markField(name, invalid) {
    var wrapper = document.querySelector(fieldSelector(name));
    if (!wrapper) return;
    var control = wrapper.querySelector("input, select");
    if (control) control.setAttribute("aria-invalid", invalid ? "true" : "false");
  }

  function renderErrors(errors) {
    var box = document.querySelector("[data-setup-error]");
    var list = document.querySelector("[data-setup-error-list]");
    if (!box || !list) return;
    list.textContent = "";
    all("[data-field] input, [data-field] select").forEach(function (control) {
      control.setAttribute("aria-invalid", "false");
    });
    if (!errors.length) {
      box.hidden = true;
      return;
    }
    errors.forEach(function (error) {
      var item = document.createElement("li");
      item.textContent = error.message;
      list.appendChild(item);
      markField(error.field, true);
    });
    box.hidden = false;
  }

  function render() {
    var raw = readConfig();
    var errors = validate(raw);
    renderErrors(errors);

    var composeNode = byId("cmd-docker-compose");
    var envNode = byId("cmd-docker-env");
    var firstAccess = document.querySelector("[data-first-access-url]");
    var healthNode = byId("cmd-docker-health");
    var composeStatus = document.querySelector("[data-compose-status]");
    var envStatus = document.querySelector("[data-env-status]");

    if (errors.length) {
      if (composeNode) composeNode.textContent = "# Corrija os campos acima para gerar o Compose.";
      if (envNode) envNode.textContent = "# Corrija os campos acima para gerar o .env.docker.";
      if (firstAccess) firstAccess.textContent = "Corrija o modo de acesso.";
      if (healthNode) healthNode.textContent = "# Corrija o modo de acesso.";
      setCopyEnabled("cmd-docker-compose", false);
      setCopyEnabled("cmd-docker-env", false);
      if (composeStatus) composeStatus.textContent = "Configuração inválida.";
      if (envStatus) envStatus.textContent = "Configuração inválida.";
      return;
    }

    var config = build(raw);
    if (!config) {
      if (composeNode) composeNode.textContent = "# Topologia não suportada pelo gerador.";
      if (envNode) envNode.textContent = "# Topologia não suportada pelo gerador.";
      if (firstAccess) firstAccess.textContent = "Configure a topologia manualmente.";
      if (healthNode) healthNode.textContent = "# Configure a topologia manualmente.";
      setCopyEnabled("cmd-docker-compose", false);
      setCopyEnabled("cmd-docker-env", false);
      if (composeStatus) composeStatus.textContent = "Topologia não suportada pelo gerador.";
      if (envStatus) envStatus.textContent = "Topologia não suportada pelo gerador.";
      return;
    }

    if (envNode) envNode.textContent = envText(config);
    setCopyEnabled("cmd-docker-env", true);
    if (envStatus) envStatus.textContent = "Configuração pronta. Os segredos continuam como placeholders.";

    if (composeNode) {
      composeNode.textContent = beta
        ? composeText(config)
        : "# Versão indisponível: o manifesto Beta não pôde ser validado.\n# Nenhum Compose será gerado com uma versão inventada.";
    }
    setCopyEnabled("cmd-docker-compose", Boolean(beta));
    if (composeStatus) {
      composeStatus.textContent = beta
        ? "Imagem fixa em " + beta.version + ". " + config.note
        : "Aguardando a validação do manifesto Beta para liberar o Compose.";
    }

    if (firstAccess) firstAccess.textContent = config.firstAccess;
    if (healthNode) healthNode.textContent = "curl -fsS " + config.health;
  }

  function updateVersionUI() {
    if (beta) {
      setText("[data-beta-version]", beta.version);
      setText("[data-beta-date]", beta.dateLabel);
      setText("[data-beta-tag]", beta.version);
      all("[data-beta-command]").forEach(function (node) {
        node.textContent = "curl -fsSLo /tmp/contabase-install.sh " + site.activeOrigin +
          "/beta/install.sh && CONTABASE_VERSION=" + beta.version +
          " bash /tmp/contabase-install.sh";
      });
      all("[data-beta-release-link]").forEach(function (link) {
        link.href = "https://github.com/contabase-app/contabase/releases/tag/" + beta.version;
      });
      var arch = byId("cmd-docker-arch");
      if (arch) {
        arch.textContent = "docker manifest inspect ghcr.io/contabase-app/contabase:" + beta.version;
      }
      all("[data-version-dependent]").forEach(function (block) {
        setBlockCopyEnabled(block, true);
      });
      return;
    }

    setText("[data-beta-version]", betaFailed ? "indisponível" : "consultando...");
    setText("[data-beta-date]", betaFailed ? "data indisponível" : "consultando data...");
    setText("[data-beta-tag]", "vX.Y.Z");
    all("[data-beta-command]").forEach(function (node) {
      node.textContent = betaFailed
        ? "# Versão indisponível: o manifesto Beta não pôde ser validado."
        : "# A versão será exibida após validar o canal.";
    });
    arch = byId("cmd-docker-arch");
    if (arch) {
      arch.textContent = betaFailed
        ? "# Versão indisponível: aguarde a validação do manifesto Beta."
        : "docker manifest inspect ghcr.io/contabase-app/contabase:vX.Y.Z";
    }
    all("[data-version-dependent]").forEach(function (block) {
      setBlockCopyEnabled(block, false);
    });
  }

  function activateTab(index, moveFocus) {
    var tabs = all("[data-setup-tab]");
    if (!tabs.length) return;
    tabs.forEach(function (tab, i) {
      var selected = i === index;
      tab.setAttribute("aria-selected", selected ? "true" : "false");
      tab.tabIndex = selected ? 0 : -1;
      var panel = byId(tab.getAttribute("aria-controls"));
      if (panel) panel.hidden = !selected;
    });
    if (moveFocus && tabs[index]) tabs[index].focus();
  }

  function tabIndexForHash(hash) {
    var key = String(hash || "").replace(/^#/, "");
    var tabs = all("[data-setup-tab]");
    for (var i = 0; i < tabs.length; i += 1) {
      if (tabs[i].getAttribute("data-setup-tab") === key) return i;
    }
    return -1;
  }

  function initTabs() {
    var tabs = all("[data-setup-tab]");
    if (!tabs.length) return;
    tabs.forEach(function (tab, i) {
      tab.addEventListener("click", function () {
        activateTab(i, false);
        if (window.history && window.history.replaceState) {
          window.history.replaceState(null, "", "#" + tab.getAttribute("data-setup-tab"));
        }
      });
      tab.addEventListener("keydown", function (event) {
        var next = null;
        if (event.key === "ArrowRight") next = (i + 1) % tabs.length;
        if (event.key === "ArrowLeft") next = (i - 1 + tabs.length) % tabs.length;
        if (event.key === "Home") next = 0;
        if (event.key === "End") next = tabs.length - 1;
        if (next === null) return;
        event.preventDefault();
        activateTab(next, true);
      });
    });
    var initialTab = tabIndexForHash(window.location.hash);
    activateTab(initialTab >= 0 ? initialTab : 0, false);
    window.addEventListener("hashchange", function () {
      var index = tabIndexForHash(window.location.hash);
      if (index >= 0) activateTab(index, false);
    });
  }

  function initConfigurator() {
    if (!document.querySelector("[data-setup-configurator]")) return;
    all("[data-setup-mode]").forEach(function (input) {
      input.addEventListener("change", function () {
        syncFields();
        render();
      });
    });
    all("[data-setup-configurator] input, [data-setup-configurator] select").forEach(function (input) {
      input.addEventListener("input", render);
      input.addEventListener("change", function () {
        if (input.hasAttribute("data-setup-topology")) syncFields();
        render();
      });
    });
  }

  function formatReleaseDate(value) {
    if (!value) return "data indisponível";
    var date = new Date(value);
    if (isNaN(date.getTime())) return "data indisponível";
    return new Intl.DateTimeFormat("pt-BR", {
      day: "2-digit",
      month: "2-digit",
      year: "numeric",
      timeZone: "UTC"
    }).format(date);
  }

  function initReleaseNotes() {
    var panel = document.querySelector("[data-release-notes]");
    if (!panel) return;
    var versionNode = document.querySelector("[data-release-version]");
    var dateNode = document.querySelector("[data-release-date]");
    var titleNode = document.querySelector("[data-release-title]");
    var listNode = document.querySelector("[data-release-list]");
    var statusNode = document.querySelector("[data-release-status]");
    var linkNode = document.querySelector("[data-release-link]");

    function fail() {
      panel.setAttribute("aria-busy", "false");
      if (statusNode) {
        statusNode.classList.add("is-error");
        statusNode.textContent = "Não foi possível carregar as novidades agora. Consulte as notas no GitHub.";
      }
      if (titleNode) titleNode.textContent = "Novidades indisponíveis";
    }

    fetch(site.releaseNotesManifest || "/channels/beta-notes.json", {
      cache: "no-cache",
      credentials: "same-origin"
    })
      .then(function (response) {
        if (!response.ok) throw new Error("HTTP " + response.status);
        return response.json();
      })
      .then(function (data) {
        if (!data || data.schema_version !== 1 || typeof data.version !== "string") {
          throw new Error("Snapshot de novidades inválido.");
        }
        panel.setAttribute("aria-busy", "false");
        if (versionNode) versionNode.textContent = data.version;
        if (dateNode) dateNode.textContent = formatReleaseDate(data.published_at);
        if (titleNode) titleNode.textContent = data.headline || data.title || "Novidades da versão";
        if (linkNode && typeof data.html_url === "string") linkNode.href = data.html_url;
        if (listNode) {
          while (listNode.firstChild) listNode.removeChild(listNode.firstChild);
          (Array.isArray(data.items) ? data.items : []).forEach(function (item) {
            if (!item || typeof item.text !== "string") return;
            var entry = document.createElement("li");
            if (typeof item.label === "string" && item.label) {
              var label = document.createElement("strong");
              label.textContent = item.label + ": ";
              entry.appendChild(label);
            }
            entry.appendChild(document.createTextNode(item.text));
            listNode.appendChild(entry);
          });
        }
        if (statusNode) {
          statusNode.classList.remove("is-error");
          statusNode.textContent = "Notas da versão publicada. Texto atualizado a partir do GitHub.";
        }
      })
      .catch(fail);
  }

  function initChannel() {
    if (!channel) {
      betaFailed = true;
      betaLoaded = true;
      updateVersionUI();
      render();
      return;
    }
    channel.load().then(function (result) {
      beta = result;
      betaLoaded = true;
      updateVersionUI();
      render();
    }).catch(function () {
      betaFailed = true;
      betaLoaded = true;
      updateVersionUI();
      render();
    });
  }

  initTabs();
  initConfigurator();
  initReleaseNotes();
  syncFields();
  updateVersionUI();
  render();
  initChannel();

  // Keep a reference for debugging in local validation without exposing secrets.
  window.ContaBaseSetup = Object.freeze({
    betaLoaded: function () { return betaLoaded; },
    betaFailed: function () { return betaFailed; },
    version: function () { return beta ? beta.version : null; }
  });
})();
