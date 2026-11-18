import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { createRequire } from "node:module";
import fs from "node:fs";
import http from "node:http";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

const require = createRequire(import.meta.url);
const { chromium } = require("../../scripts/demo/node_modules/playwright");

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");
const publicDir = path.join(root, "public");
const betaManifest = JSON.parse(fs.readFileSync(path.join(publicDir, "channels", "beta.json"), "utf8"));
const betaVersion = betaManifest.version;

const types = {
  ".html": "text/html; charset=utf-8",
  ".css": "text/css; charset=utf-8",
  ".js": "text/javascript; charset=utf-8",
  ".json": "application/json; charset=utf-8",
  ".sh": "application/x-sh; charset=utf-8",
  ".py": "text/x-python; charset=utf-8",
  ".png": "image/png",
  ".webp": "image/webp",
  ".woff2": "font/woff2",
  ".woff": "font/woff",
  ".svg": "image/svg+xml",
  ".ico": "image/x-icon",
  ".txt": "text/plain; charset=utf-8",
  ".xml": "application/xml; charset=utf-8"
};

function startServer() {
  return new Promise((resolve, reject) => {
    const server = http.createServer((request, response) => {
      let pathname = decodeURIComponent(new URL(request.url, "http://127.0.0.1").pathname);
      if (pathname === "/") pathname = "/index.html";
      if (pathname === "/setup") pathname = "/setup/index.html";
      if (pathname === "/setup/") pathname = "/setup/index.html";
      let file = path.join(publicDir, pathname);
      if (!file.startsWith(publicDir)) {
        response.writeHead(403).end("forbidden");
        return;
      }
      if (fs.existsSync(file) && fs.statSync(file).isDirectory()) {
        file = path.join(file, "index.html");
      }
      if (!fs.existsSync(file)) {
        response.writeHead(404, { "content-type": "text/html; charset=utf-8" });
        response.end(fs.readFileSync(path.join(publicDir, "404.html")));
        return;
      }
      response.writeHead(200, { "content-type": types[path.extname(file)] || "application/octet-stream" });
      response.end(fs.readFileSync(file));
    });
    server.on("error", reject);
    server.listen(0, "127.0.0.1", () => {
      resolve({ server, origin: "http://127.0.0.1:" + server.address().port });
    });
  });
}

async function stubStarsSnapshot(context) {
  await context.route("**/github.json", (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        schema_version: 1,
        repository: "contabase-app/contabase",
        stars: 1234,
        updated_at: "2026-11-04T00:00:00Z"
      })
    })
  );
}

async function stubReleaseNotes(context) {
  await context.route("**/channels/beta-notes.json", (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        schema_version: 1,
        channel: "beta",
        version: betaVersion,
        title: "ContaBase " + betaVersion,
        headline: betaVersion + ": Cancelamentos e estornos",
        published_at: "2026-11-01T23:09:58Z",
        html_url: "https://github.com/contabase-app/contabase/releases/tag/" + betaVersion,
        items: [
          { label: "", text: "Primeira novidade da versão." },
          { label: "Atualização", text: "Faça backup antes de atualizar." }
        ],
        updated_at: "2027-01-02T12:00:00Z"
      })
    })
  );
}

async function waitForVersion(page, expected) {
  await page.waitForFunction(
    (value) => {
      const node = document.querySelector("[data-beta-version]");
      return node && node.textContent.trim() === value;
    },
    expected,
    { timeout: 10000 }
  );
}

function parseRgb(value) {
  return (value.match(/\d+/g) || []).slice(0, 3).map(Number);
}

function relativeLuminance(rgb) {
  const channels = rgb.map((channel) => {
    const value = channel / 255;
    return value <= 0.03928 ? value / 12.92 : Math.pow((value + 0.055) / 1.055, 2.4);
  });
  return 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2];
}

function contrastRatio(first, second) {
  const a = relativeLuminance(first);
  const b = relativeLuminance(second);
  return (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
}

function composeConfig(compose, env) {
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), "contabase-setup-"));
  fs.writeFileSync(path.join(directory, "docker-compose.yml"), compose, { mode: 0o600 });
  fs.writeFileSync(path.join(directory, ".env.docker"), env, { mode: 0o600 });
  try {
    execFileSync("docker", ["compose", "config", "--quiet"], {
      cwd: directory,
      stdio: "pipe",
      env: { PATH: process.env.PATH, HOME: process.env.HOME }
    });
  } finally {
    fs.rmSync(directory, { recursive: true, force: true });
  }
}

function assertEnv(env, expected) {
  for (const [key, value] of Object.entries(expected)) {
    assert.match(env, new RegExp("^" + key + "=" + value.replace(/[.*+?^${}()|[\]\\]/g, "\\$&") + "$", "m"), key);
  }
  assert.doesNotMatch(env, /latest/, "env must not use latest");
  assert.doesNotMatch(env, /0\.0\.0\.0\/0/, "env must not trust every proxy");
}

const { server, origin } = await startServer();
const browser = await chromium.launch({ headless: true });
const errors = [];

try {
  const context = await browser.newContext({
    colorScheme: "light",
    viewport: { width: 1440, height: 1000 },
    permissions: ["clipboard-read", "clipboard-write"]
  });
  await stubStarsSnapshot(context);
  await stubReleaseNotes(context);
  const page = await context.newPage();
  page.on("console", (message) => {
    if (message.type() === "error") errors.push("console: " + message.text());
  });
  page.on("pageerror", (error) => errors.push("pageerror: " + error.message));

  await page.goto(origin + "/", { waitUntil: "networkidle" });
  await waitForVersion(page, betaVersion);
  await page.waitForFunction(() => {
    const node = document.querySelector(".lp-header-github [data-github-stars-count]");
    return node && node.textContent.trim() === "1.234";
  });
  assert.equal(await page.locator(".lp-header-github [data-github-stars]").getAttribute("hidden"), null);
  assert.match(await page.locator(".lp-header-github").getAttribute("aria-label"), /1\.234 estrelas/);
  assert.equal(await page.locator("[data-github-stars]").count(), 2);
  assert.equal(await page.locator("[data-beta-date]").count(), 0);
  assert.equal(await page.locator("[data-stable-version]").count(), 0);
  assert.equal(await page.locator("[data-stable-name]").count(), 0);
  const versionBadge = (await page.locator(".lp-status-badge--version").textContent()).replace(/\s+/g, " ").trim();
  assert.ok(versionBadge.includes("Versão:"));
  assert.ok(versionBadge.includes(betaVersion));
  const hardwareColumn = (await page.locator(".lp-install-compact-side").textContent()).replace(/\s+/g, " ").trim();
  assert.ok(hardwareColumn.includes("Hardware recomendado"));
  assert.ok(hardwareColumn.includes("2 vCPU"));
  assert.ok(!hardwareColumn.includes("Versão publicada"));
  assert.ok(!hardwareColumn.includes("publicada em"));
  assert.ok(!hardwareColumn.includes("Canais:"));
  const leftLede = (await page.locator(".lp-install-compact-main > .lp-install-lede").textContent()).trim();
  assert.match(leftLede, /menos etapas manuais/);
  assert.equal(await page.locator(".lp-install-compact-main h3").count(), 0);
  const leftCard = (await page.locator(".lp-install-compact-main").textContent()).replace(/\s+/g, " ").trim();
  assert.ok(leftCard.includes("métodos liberados para a sua versão"));
  assert.ok(!leftCard.includes("catálogo homologado"));
  assert.equal((await page.locator("#hw-title").textContent()).trim(), "Hardware recomendado");
  assert.match(await page.locator(".lp-hw-table").textContent(), /2 vCPU/);
  assert.equal(await page.title(), "ContaBase | Base financeira self-hosted, privada e open-source");
  assert.ok((await page.locator("#instalacao a[href='/setup']").count()) >= 1);
  assert.equal(await page.locator("#panel-compose").count(), 0);
  assert.equal(await page.locator("#panel-source").count(), 0);

  const homeCommand = (await page.locator("#cmd-home-install").textContent()).trim();
  await page.locator("[data-copy-target='cmd-home-install']").click();
  await page.waitForFunction(() => document.querySelector("[data-copy-target='cmd-home-install'] [data-copy-label]").textContent === "Copiado");
  assert.equal((await page.evaluate(() => navigator.clipboard.readText())).trim(), homeCommand);

  const lightCodeBlock = await page.evaluate(() => {
    const block = document.querySelector(".code-block");
    const pre = block.querySelector("pre");
    const head = block.querySelector(".code-head");
    return {
      background: getComputedStyle(block).backgroundColor,
      text: getComputedStyle(pre).color,
      head: getComputedStyle(head).backgroundColor,
    };
  });
  assert.deepEqual(lightCodeBlock, { background: "rgb(248, 249, 251)", text: "rgb(27, 36, 48)", head: "rgb(238, 241, 245)" });

  await page.locator("[data-theme-toggle]").click();
  assert.equal(await page.locator("html").getAttribute("data-theme"), "dark");
  await page.reload({ waitUntil: "networkidle" });
  assert.equal(await page.locator("html").getAttribute("data-theme"), "dark");

  await page.goto(origin + "/setup", { waitUntil: "networkidle" });
  await waitForVersion(page, betaVersion);
  await page.waitForFunction(() => {
    const node = document.querySelector(".lp-header-github [data-github-stars-count]");
    return node && node.textContent.trim() === "1.234";
  });
  assert.equal(await page.locator("[data-github-stars]").count(), 2);
  assert.notEqual((await page.locator("[data-beta-date]").first().textContent()).trim(), "consultando data...");
  assert.equal(await page.title(), "Instalação Beta | ContaBase");
  assert.equal((await page.locator("a[href='#novidades']").first().textContent()).trim(), "Novidades da versão");
  assert.equal((await page.locator(".setup-hero-actions a[href='#metodos']").textContent()).trim(), "Escolha como instalar");
  assert.equal(await page.locator("#metodo-guiado").isVisible(), true);
  assert.equal(await page.locator("#novidades").isVisible(), true);
  await page.waitForFunction((value) => document.querySelector("[data-release-version]").textContent.trim() === value, betaVersion);
  assert.match(await page.locator("[data-release-title]").textContent(), /Cancelamentos e estornos/);
  assert.equal(await page.locator("[data-release-list] li").count(), 2);
  assert.ok((await page.locator("[data-release-link]").getAttribute("href")).endsWith("/releases/tag/" + betaVersion));
  assert.match(await page.locator("[data-release-status]").textContent(), /Notas da versão publicada/);
  assert.match(await page.locator("#metodo-guiado").textContent(), /sistema não for compatível/);
  assert.equal(await page.locator("#metodo-docker").isVisible(), false);

  await page.locator("#tab-docker").click();
  assert.equal(await page.locator("#metodo-docker").isVisible(), true);
  assert.equal(await page.locator("#metodo-guiado").isVisible(), false);
  const controlCursors = await page.evaluate(() => ({
    select: getComputedStyle(document.querySelector("#setup-topology")).cursor,
    label: getComputedStyle(document.querySelector("label[for='setup-port']")).cursor,
    radio: getComputedStyle(document.querySelector("input[type='radio']")).cursor
  }));
  assert.deepEqual(controlCursors, { select: "pointer", label: "pointer", radio: "pointer" });
  assert.equal(await page.locator("[data-setup-proxy-cidr]").getAttribute("inputmode"), "text");

  let compose = (await page.locator("#cmd-docker-compose").textContent()).trim();
  let env = (await page.locator("#cmd-docker-env").textContent()).trim();
  assert.ok(compose.includes("image: ghcr.io/contabase-app/contabase:" + betaVersion));
  assert.match(compose, /127\.0\.0\.1:8080:8080/);
  assert.match(compose, /\.\/data:\/app\/data/);
  assert.doesNotMatch(compose, /image:\s+\S+:latest/);
  assertEnv(env, {
    APP_ENV: "production",
    APP_DEBUG: "false",
    PORT: "8080",
    DATABASE_URL: "file:/app/data/contabase.db",
    DATA_DIR: "/app/data",
    DB_FILE: "/app/data/contabase.db",
    UPLOADS_DIR: "/app/data/uploads",
    CONTABASE_TIMEZONE: "America/Sao_Paulo",
    APP_BASE_URL: "http://localhost:8080",
    ALLOWED_HOSTS: "localhost,127.0.0.1,::1",
    CONTABASE_ACCESS_MODE: "local-docker",
    TRUSTED_PROXIES: "",
    CONTABASE_FEATURE_INVESTMENTS: "false",
    CONTABASE_SETUP_TOKEN: "__PREENCHA_LOCALMENTE__",
    AUTH_ENCRYPTION_KEY: "__PREENCHA_LOCALMENTE__",
    SECURITY_MASTER_KEY: "__PREENCHA_LOCALMENTE__"
  });
  composeConfig(compose, env);

  await page.locator("[data-setup-mode][value='lan']").check();
  await page.locator("[data-setup-lan-ip]").fill("192.168.1.50");
  await page.locator("[data-setup-port]").fill("9090");
  compose = (await page.locator("#cmd-docker-compose").textContent()).trim();
  env = (await page.locator("#cmd-docker-env").textContent()).trim();
  assert.match(compose, /192\.168\.1\.50:9090:8080/);
  assertEnv(env, {
    APP_BASE_URL: "http://192.168.1.50:9090",
    ALLOWED_HOSTS: "192.168.1.50",
    CONTABASE_ACCESS_MODE: "lan",
    TRUSTED_PROXIES: ""
  });
  composeConfig(compose, env);

  await page.locator("[data-setup-lan-ip]").fill("8.8.8.8");
  await page.waitForFunction(() => document.querySelector("[data-setup-error]").hidden === false);
  assert.match((await page.locator("[data-setup-error-list]").textContent()).trim(), /RFC1918/);
  assert.equal(await page.locator("[data-copy-target='cmd-docker-compose']").isDisabled(), true);
  assert.match((await page.locator("#cmd-docker-compose").textContent()).trim(), /^# Corrija/);

  await page.locator("[data-setup-mode][value='proxy']").check();
  await page.locator("[data-setup-domain]").fill("financeiro.example.com");
  await page.locator("[data-setup-proxy-port]").fill("8080");
  await page.locator("[data-setup-topology]").selectOption("same-host");
  compose = (await page.locator("#cmd-docker-compose").textContent()).trim();
  env = (await page.locator("#cmd-docker-env").textContent()).trim();
  assert.match(compose, /127\.0\.0\.1:8080:8080/);
  assertEnv(env, {
    APP_BASE_URL: "https://financeiro.example.com",
    ALLOWED_HOSTS: "financeiro.example.com",
    CONTABASE_ACCESS_MODE: "proxy",
    TRUSTED_PROXIES: "127.0.0.1/32"
  });
  composeConfig(compose, env);

  await page.locator("[data-setup-topology]").selectOption("other-host");
  await page.locator("[data-setup-server-ip]").fill("192.168.1.50");
  await page.locator("[data-setup-proxy-cidr]").fill("192.168.1.10/32");
  compose = (await page.locator("#cmd-docker-compose").textContent()).trim();
  env = (await page.locator("#cmd-docker-env").textContent()).trim();
  assert.match(compose, /192\.168\.1\.50:8080:8080/);
  assertEnv(env, {
    APP_BASE_URL: "https://financeiro.example.com",
    ALLOWED_HOSTS: "financeiro.example.com",
    CONTABASE_ACCESS_MODE: "proxy",
    TRUSTED_PROXIES: "192.168.1.10/32"
  });
  composeConfig(compose, env);

  await page.locator("[data-setup-proxy-cidr]").fill("192.168.1.10/24");
  env = (await page.locator("#cmd-docker-env").textContent()).trim();
  assertEnv(env, { TRUSTED_PROXIES: "192.168.1.0/24" });

  await page.locator("[data-setup-topology]").selectOption("container");
  await page.waitForFunction(() => document.querySelector("[data-setup-topology-warning]").hidden === false);
  assert.equal(await page.locator("[data-copy-target='cmd-docker-compose']").isDisabled(), true);
  assert.match((await page.locator("[data-setup-error-list]").textContent()).trim(), /container/i);

  await page.locator("[data-setup-mode][value='local']").check();
  await page.locator("[data-setup-port]").fill("8080");
  await page.waitForFunction(() => document.querySelector("[data-copy-target='cmd-docker-compose']").disabled === false);
  await page.locator("[data-copy-target='cmd-docker-compose']").click();
  await page.waitForFunction(() => document.querySelector("[data-copy-target='cmd-docker-compose'] [data-copy-label]").textContent === "Copiado");
  const copiedCompose = (await page.evaluate(() => navigator.clipboard.readText())).trim();
  assert.match(copiedCompose, /127\.0\.0\.1:8080:8080/);

  await page.locator("#tab-guiado").focus();
  await page.keyboard.press("ArrowRight");
  assert.equal(await page.locator("#tab-docker").getAttribute("aria-selected"), "true");
  assert.equal(await page.evaluate(() => document.activeElement.id), "tab-docker");

  await page.goto(origin + "/setup#docker", { waitUntil: "networkidle" });
  assert.equal(await page.locator("#metodo-docker").isVisible(), true);
  await page.locator("a[href='#novidades']").first().click();
  assert.equal(await page.locator("#metodo-docker").isVisible(), true);

  const darkContext = await browser.newContext({
    colorScheme: "dark",
    viewport: { width: 1440, height: 900 }
  });
  await stubStarsSnapshot(darkContext);
  const darkPage = await darkContext.newPage();
  await darkPage.goto(origin + "/setup", { waitUntil: "networkidle" });
  await waitForVersion(darkPage, betaVersion);
  await darkPage.locator("#tab-docker").click();
  await darkPage.locator("[data-setup-mode][value='lan']").check();
  const placeholderColors = await darkPage.evaluate(() => {
    const input = document.querySelector("#setup-lan-ip");
    return {
      color: getComputedStyle(input, "::placeholder").color,
      background: getComputedStyle(input).backgroundColor
    };
  });
  assert.ok(
    contrastRatio(parseRgb(placeholderColors.color), parseRgb(placeholderColors.background)) >= 4.5,
    JSON.stringify(placeholderColors)
  );
  await darkContext.close();

  const noJsContext = await browser.newContext({
    colorScheme: "light",
    javaScriptEnabled: false
  });
  const noJsPage = await noJsContext.newPage();
  await noJsPage.goto(origin + "/setup", { waitUntil: "domcontentloaded" });
  assert.equal(await noJsPage.locator("[data-release-notes]").isVisible(), false);
  assert.equal(await noJsPage.locator(".setup-version-head .version-value").isVisible(), false);
  assert.equal(await noJsPage.locator("p.field-note").filter({ hasText: "Versão e data exigem JavaScript." }).isVisible(), true);
  assert.equal(await noJsPage.locator(".setup-tabs").isVisible(), false);
  assert.equal(await noJsPage.locator("#metodo-docker").isVisible(), true);
  assert.equal(await noJsPage.locator("#metodo-source").isVisible(), true);
  await noJsPage.goto(origin + "/", { waitUntil: "domcontentloaded" });
  assert.equal(await noJsPage.locator(".lp-status-badge--version").isVisible(), false);
  assert.equal(await noJsPage.locator("p.field-note").filter({ hasText: "A versão do canal é carregada pelo manifesto." }).isVisible(), true);
  assert.equal(await noJsPage.locator(".lp-demo-shell").isVisible(), false);
  assert.equal(await noJsPage.locator("[data-demo-frame='desktop']").getAttribute("src"), "about:blank");
  assert.match(
    await noJsPage.locator("[data-demo-fallback='desktop'] img").getAttribute("src"),
    /^data:image/
  );
  await noJsContext.close();

  const manifestContext = await browser.newContext({ colorScheme: "light" });
  await stubStarsSnapshot(manifestContext);
  const manifestPage = await manifestContext.newPage();
  await manifestPage.route("**/channels/beta.json", (route) => route.fulfill({ status: 500, body: "unavailable" }));
  await manifestPage.goto(origin + "/setup", { waitUntil: "networkidle" });
  await manifestPage.waitForFunction(() => document.querySelector("[data-beta-version]").textContent.trim() === "indisponível");
  assert.equal(await manifestPage.locator("[data-copy-target='cmd-docker-compose']").isDisabled(), true);
  assert.equal(await manifestPage.locator("[data-copy-target='cmd-guided-pinned']").isDisabled(), true);
  assert.match((await manifestPage.locator("#cmd-docker-compose").textContent()).trim(), /Versão indisponível/);
  await manifestContext.close();

  const dynamicContext = await browser.newContext({ colorScheme: "light" });
  await stubStarsSnapshot(dynamicContext);
  const dynamicPage = await dynamicContext.newPage();
  await dynamicPage.route("**/channels/beta.json", (route) => route.fulfill({
    status: 200,
    contentType: "application/json",
    body: JSON.stringify({
      schema_version: 1,
      channel: "beta",
      display_name: "Beta",
      next_display_name: "Beta 10",
      version: "v1.0.0-beta.9",
      release_type: "beta",
      published_at: "2027-01-02T12:00:00Z",
      notes_url: "https://example.com/release"
    })
  }));
  await dynamicPage.goto(origin + "/setup", { waitUntil: "networkidle" });
  await waitForVersion(dynamicPage, "v1.0.0-beta.9");
  assert.equal((await dynamicPage.locator("[data-beta-date]").first().textContent()).trim(), "02/01/2027");
  await dynamicPage.locator("#tab-docker").click();
  assert.ok((await dynamicPage.locator("#cmd-docker-compose").textContent()).includes(":v1.0.0-beta.9"));
  assert.ok((await dynamicPage.locator("#cmd-release-download").textContent()).includes("v1.0.0-beta.9"));
  assert.ok((await dynamicPage.locator("#cmd-guided-pinned").textContent()).includes("v1.0.0-beta.9"));
  assert.ok((await dynamicPage.locator("[data-beta-release-link]").getAttribute("href")).endsWith("/releases/tag/v1.0.0-beta.9"));
  await dynamicContext.close();

  const stableContext = await browser.newContext({ colorScheme: "light" });
  await stubStarsSnapshot(stableContext);
  await stubReleaseNotes(stableContext);
  const stablePage = await stableContext.newPage();
  await stablePage.route("**/channels/stable.json", (route) => route.fulfill({
    status: 200,
    contentType: "application/json",
    body: JSON.stringify({
      schema_version: 1,
      channel: "stable",
      display_name: "Stable",
      next_display_name: null,
      version: "v1.0.0",
      release_type: "stable",
      published_at: "2027-02-03T12:00:00Z",
      notes_url: "https://example.com/stable"
    })
  }));
  await stablePage.goto(origin + "/setup", { waitUntil: "networkidle" });
  await waitForVersion(stablePage, betaVersion);
  await stablePage.waitForFunction((value) => document.querySelector("[data-release-version]").textContent.trim() === value, betaVersion);
  assert.equal(await stablePage.locator("[data-stable-version]").count(), 0);
  assert.ok((await stablePage.locator("[data-beta-release-link]").getAttribute("href")).endsWith("/releases/tag/" + betaVersion));
  await stableContext.close();

  const starsErrorContext = await browser.newContext({ colorScheme: "light" });
  await starsErrorContext.route("**/github.json", (route) => route.fulfill({ status: 500, body: "unavailable" }));
  const starsErrorPage = await starsErrorContext.newPage();
  await starsErrorPage.goto(origin + "/", { waitUntil: "networkidle" });
  assert.equal(await starsErrorPage.locator("[data-github-stars]").first().isHidden(), true);
  assert.equal(await starsErrorPage.locator(".lp-header-github [data-github-stars]").first().isHidden(), true);
  await starsErrorContext.close();

  const notesErrorContext = await browser.newContext({ colorScheme: "light" });
  await notesErrorContext.route("**/channels/beta-notes.json", (route) => route.fulfill({ status: 500, body: "unavailable" }));
  const notesErrorPage = await notesErrorContext.newPage();
  await notesErrorPage.goto(origin + "/setup", { waitUntil: "networkidle" });
  await notesErrorPage.waitForFunction(() => document.querySelector("[data-release-title]").textContent === "Novidades indisponíveis");
  assert.match(await notesErrorPage.locator("[data-release-status]").textContent(), /Consulte as notas no GitHub/);
  await notesErrorContext.close();

  await page.goto(origin + "/bootstrap.html", { waitUntil: "networkidle" });
  await page.waitForFunction(() => {
    const node = document.querySelector("#bootstrap-code");
    return node && node.textContent.includes("CHANNEL_BASE");
  });
  assert.match(await page.locator("#bootstrap-code").textContent(), /contabase\.pages\.dev/);
  assert.equal(await page.locator(".lp-header-install").count(), 1);
  assert.equal(await page.locator(".lp-footer-grid").count(), 1);
  await page.waitForFunction(() => {
    const node = document.querySelector(".lp-header-github [data-github-stars-count]");
    return node && node.textContent.trim() === "1.234";
  });

  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto(origin + "/404.html", { waitUntil: "networkidle" });
  const inicioLink = await page.locator(".footer-links a").filter({ hasText: "Início" }).boundingBox();
  assert.ok(inicioLink && inicioLink.width >= 44, JSON.stringify(inicioLink));
  await page.setViewportSize({ width: 1440, height: 1000 });

  assert.deepEqual(errors, []);

  const notFound = await page.goto(origin + "/nao-existe", { waitUntil: "domcontentloaded" });
  assert.equal(notFound.status(), 404);
  assert.match(await page.title(), /Página não encontrada/);

  console.log("Browser setup tests: OK");
} finally {
  await browser.close();
  server.close();
}
