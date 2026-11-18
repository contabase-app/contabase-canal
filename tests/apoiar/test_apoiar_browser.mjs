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
const realConfig = JSON.parse(
  fs.readFileSync(path.join(root, "site", "apoiar", "config.json"), "utf8")
);
const payload = realConfig.pix.br_code;
const key = realConfig.pix.key;

const types = {
  ".html": "text/html; charset=utf-8",
  ".css": "text/css; charset=utf-8",
  ".js": "text/javascript; charset=utf-8",
  ".json": "application/json; charset=utf-8",
  ".png": "image/png",
  ".woff2": "font/woff2",
  ".woff": "font/woff",
  ".svg": "image/svg+xml",
  ".ico": "image/x-icon"
};

function buildArtifact() {
  const temp = fs.mkdtempSync(path.join(os.tmpdir(), "apoiar-browser-"));
  fs.cpSync(path.join(root, "site", "apoiar"), path.join(temp, "site", "apoiar"), {
    recursive: true
  });
  fs.mkdirSync(path.join(temp, "public"), { recursive: true });
  fs.cpSync(path.join(root, "public", "assets"), path.join(temp, "public", "assets"), {
    recursive: true
  });
  for (const file of ["favicon.ico", "github.json"]) {
    const source = path.join(root, "public", file);
    if (fs.existsSync(source)) fs.copyFileSync(source, path.join(temp, "public", file));
  }
  const channels = path.join(root, "public", "channels");
  if (fs.existsSync(channels)) {
    fs.cpSync(channels, path.join(temp, "public", "channels"), { recursive: true });
  }
  fs.writeFileSync(
    path.join(temp, "public", "sitemap.xml"),
    '<?xml version="1.0" encoding="UTF-8"?>\n' +
      '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n' +
      "  <url><loc>https://contabase.pages.dev/</loc></url>\n" +
      "</urlset>\n"
  );
  fs.writeFileSync(
    path.join(temp, "public", "_headers"),
    "/*\n  X-Content-Type-Options: nosniff\n"
  );
  fs.copyFileSync(
    path.join(root, "site", "apoiar", "pix-qr.png"),
    path.join(temp, "pix-qr.png")
  );
  const configPath = path.join(temp, "site", "apoiar", "config.json");
  const config = JSON.parse(fs.readFileSync(configPath, "utf8"));
  config.pix.qr_image = path.join(temp, "pix-qr.png");
  fs.writeFileSync(configPath, JSON.stringify(config, null, 2));
  execFileSync(
    "python3",
    [
      path.join(root, "scripts", "support", "apoiar.py"),
      "--root",
      temp,
      "enable",
      "--config",
      configPath
    ],
    { cwd: root, stdio: "pipe" }
  );
  return temp;
}

function startServer(publicDir) {
  return new Promise((resolve, reject) => {
    const server = http.createServer((request, response) => {
      let pathname = decodeURIComponent(new URL(request.url, "http://127.0.0.1").pathname);
      if (pathname.endsWith("/")) pathname += "index.html";
      const file = path.join(publicDir, pathname);
      if (!file.startsWith(publicDir) || !fs.existsSync(file) || !fs.statSync(file).isFile()) {
        response.writeHead(404).end("not found");
        return;
      }
      response.writeHead(200, {
        "content-type": types[path.extname(file)] || "application/octet-stream"
      });
      response.end(fs.readFileSync(file));
    });
    server.on("error", reject);
    server.listen(0, "127.0.0.1", () => {
      resolve({ server, origin: "http://127.0.0.1:" + server.address().port });
    });
  });
}

function parseRgb(value) {
  return (value.match(/[\d.]+/g) || []).slice(0, 3).map(Number);
}

function luminance([red, green, blue]) {
  const channels = [red, green, blue].map((channel) => {
    const value = channel / 255;
    return value <= 0.03928 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2];
}

function contrast(first, second) {
  const a = luminance(parseRgb(first));
  const b = luminance(parseRgb(second));
  return (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
}

async function clipboardText(page) {
  return page.evaluate(() => navigator.clipboard.readText());
}

async function checkResponsiveLayout(page, width) {
  await page.setViewportSize({ width, height: 900 });
  await page.waitForTimeout(120);
  const metrics = await page.evaluate(() => {
    const documentElement = document.documentElement;
    const article = document.querySelector(".apoiar-method--pix");
    const copy = document.querySelector(".apoiar-pix-copy");
    const qr = document.querySelector(".apoiar-qr--feature");
    const keyNode = document.querySelector("#apoiar-pix-key");
    const codeNode = document.querySelector("#apoiar-pix-brcode");
    const codePanel = codeNode.closest(".apoiar-pix-field");
    const buttons = [...document.querySelectorAll("button[data-pix-copy]")];
    const rect = (node) => node.getBoundingClientRect().toJSON();
    return {
      pageOverflow: documentElement.scrollWidth - window.innerWidth,
      articleOverflow: article.scrollWidth - article.clientWidth,
      codeOverflow: codePanel.scrollWidth - codePanel.clientWidth,
      codeNodeOverflow: codeNode.scrollWidth - codeNode.clientWidth,
      codeVisible: codeNode.getBoundingClientRect().height > 0,
      keyVisible: keyNode.getBoundingClientRect().height > 0,
      keyWidth: keyNode.getBoundingClientRect().width,
      keyContentWidth: keyNode.scrollWidth,
      buttonHeights: buttons.map((button) => button.getBoundingClientRect().height),
      copyRect: rect(copy),
      qrRect: rect(qr),
      qrCenter: rect(qr).left + rect(qr).width / 2,
      viewportCenter: window.innerWidth / 2,
      qrVisible: rect(qr).width > 0 && rect(qr).height > 0
    };
  });
  assert.ok(metrics.pageOverflow <= 1, `${width}px: overflow horizontal da página`);
  assert.ok(metrics.articleOverflow <= 1, `${width}px: overflow no card PIX`);
  assert.ok(metrics.codeOverflow <= 1, `${width}px: overflow no bloco do BR Code`);
  assert.ok(metrics.codeNodeOverflow <= 1, `${width}px: BR Code não deve causar overflow`);
  assert.ok(metrics.codeVisible, `${width}px: BR Code deve ser legível no carregamento`);
  assert.ok(metrics.keyVisible, `${width}px: chave PIX deve permanecer visível`);
  assert.ok(metrics.keyWidth > 40, `${width}px: chave PIX sem largura legível`);
  assert.ok(metrics.qrVisible, `${width}px: QR Code deve estar visível`);
  for (const height of metrics.buttonHeights) {
    assert.ok(height >= 44, `${width}px: botão com altura ${height}px abaixo de 44px`);
  }
  if (width > 820) {
    assert.ok(
      metrics.qrRect.left >= metrics.copyRect.right - 1,
      `${width}px: QR Code deve ficar ao lado no desktop/tablet`
    );
  } else {
    assert.ok(
      metrics.qrRect.top >= metrics.copyRect.bottom - 1,
      `${width}px: QR Code deve ficar abaixo no mobile/tablet`
    );
    assert.ok(
      Math.abs(metrics.qrCenter - metrics.viewportCenter) <= 2,
      `${width}px: QR Code deve ficar centralizado`
    );
  }
}

const temp = buildArtifact();
const { server, origin } = await startServer(path.join(temp, "public"));
let browser;
try {
  browser = await chromium.launch({ headless: true });
  const context = await browser.newContext({ viewport: { width: 1280, height: 900 } });
  await context.grantPermissions(["clipboard-read", "clipboard-write"], { origin });
  const externalRequests = [];
  context.on("request", (request) => {
    if (!request.url().startsWith(origin) && !request.url().startsWith("data:")) {
      externalRequests.push(request.url());
    }
  });
  const page = await context.newPage();
  const consoleErrors = [];
  page.on("console", (message) => {
    if (message.type() === "error") consoleErrors.push(message.text());
  });
  page.on("pageerror", (error) => consoleErrors.push(error.message));
  await page.goto(origin + "/apoiar/", { waitUntil: "networkidle" });

  await page.locator("#apoiar-title").waitFor();
  assert.equal(await page.locator("#apoiar-pix-brcode").textContent(), payload);
  assert.equal(await page.locator("#apoiar-pix-key").textContent(), key);
  assert.equal(await page.locator("#apoiar-pix-brcode").isVisible(), true);
  assert.equal(await page.locator("#apoiar-pix-key").isVisible(), true);
  assert.equal(
    await page.locator('button[data-pix-copy="brcode"]').innerText(),
    "Copiar PIX Copia e Cola"
  );
  assert.equal(await page.locator('button[data-pix-copy="key"]').innerText(), "Copiar chave PIX");
  assert.equal(await page.locator(".apoiar-pix-option--brcode details").count(), 0);
  assert.equal(await page.locator(".apoiar-pix-option--brcode summary").count(), 0);
  assert.equal(
    await page.locator("body").innerText().then((text) => text.includes("Ver código completo")),
    false
  );
  assert.match(await page.locator("body").innerText(), /PIX Copia e Cola/);
  assert.match(await page.locator("body").innerText(), /Você escolhe o valor da contribuição\./);
  assert.equal(await page.locator('a[href="https://github.com/sponsors/contabase-app"]').count(), 1);
  assert.equal(await page.locator("body").innerText().then((text) => text.includes("Comando copiado.")), false);

  const qr = page.locator(".apoiar-qr-image");
  await qr.scrollIntoViewIfNeeded();
  assert.equal(await qr.evaluate((node) => node.complete && node.naturalWidth), 1020);
  const qrResponse = await page.request.get(origin + "/apoiar/pix-qr.png");
  assert.equal(qrResponse.status(), 200);
  assert.match(qrResponse.headers()["content-type"] || "", /image\/png/);

  await page.locator('button[data-pix-copy="brcode"]').click();
  assert.equal(await clipboardText(page), payload);
  assert.equal(
    await page.locator("#apoiar-brcode-feedback").textContent(),
    "PIX Copia e Cola copiado!"
  );
  assert.equal(await page.locator("#apoiar-brcode-feedback").getAttribute("role"), "status");
  assert.equal(await page.locator("#apoiar-brcode-feedback").getAttribute("aria-live"), "polite");

  await page.locator('button[data-pix-copy="key"]').click();
  assert.equal(await clipboardText(page), key);
  assert.equal(await page.locator("#apoiar-key-feedback").textContent(), "Chave PIX copiada!");
  assert.notEqual(payload, key);

  await page.locator('button[data-pix-copy="key"]').focus();
  await page.keyboard.press("Enter");
  assert.equal(await clipboardText(page), key);

  await page.locator('button[data-pix-copy="brcode"]').focus();
  await page.keyboard.press("Shift+Tab");
  await page.keyboard.press("Tab");
  const focusStyle = await page.evaluate(() => {
    const button = document.querySelector('button[data-pix-copy="brcode"]');
    const style = getComputedStyle(button);
    return {
      active: document.activeElement === button,
      focusVisible: button.matches(":focus-visible"),
      outlineStyle: style.outlineStyle,
      outlineWidth: parseFloat(style.outlineWidth)
    };
  });
  assert.equal(focusStyle.active, true);
  assert.equal(focusStyle.focusVisible, true);
  assert.notEqual(focusStyle.outlineStyle, "none");
  assert.ok(focusStyle.outlineWidth >= 2);

  await page.evaluate(() => {
    Object.defineProperty(navigator, "clipboard", {
      configurable: true,
      value: { writeText: () => Promise.reject(new Error("denied")) }
    });
    document.execCommand = () => false;
  });
  await page.locator('button[data-pix-copy="brcode"]').click();
  await page.waitForTimeout(100);
  assert.equal(
    await page.locator("#apoiar-brcode-feedback").textContent(),
    "Não foi possível copiar. Selecione e copie manualmente."
  );
  assert.equal(await page.locator("#apoiar-pix-brcode").isVisible(), true);
  assert.equal(await page.evaluate(() => window.getSelection().toString()), payload);
  assert.notEqual(
    await page.locator("#apoiar-brcode-feedback").textContent(),
    "PIX Copia e Cola copiado!"
  );

  await page.reload({ waitUntil: "networkidle" });
  await context.grantPermissions(["clipboard-read", "clipboard-write"], { origin });

  for (const width of [1280, 834, 390]) {
    await checkResponsiveLayout(page, width);
  }

  const colors = await page.evaluate(() => {
    const button = document.querySelector('button[data-pix-copy="brcode"]');
    const body = document.body;
    const buttonStyle = getComputedStyle(button);
    const bodyStyle = getComputedStyle(body);
    return {
      buttonText: buttonStyle.color,
      buttonBackground: buttonStyle.backgroundColor,
      bodyText: bodyStyle.color,
      bodyBackground: bodyStyle.backgroundColor
    };
  });
  assert.ok(
    contrast(colors.buttonText, colors.buttonBackground) >= 4.5,
    "contraste do botão principal abaixo de 4.5:1"
  );
  assert.ok(
    contrast(colors.bodyText, colors.bodyBackground) >= 4.5,
    "contraste do texto abaixo de 4.5:1"
  );
  assert.equal(
    await page.locator("#year").textContent(),
    String(new Date().getFullYear())
  );

  await page.locator("[data-theme-toggle]").click();
  assert.equal(
    await page.evaluate(() => document.documentElement.getAttribute("data-theme")),
    "dark"
  );
  const darkColors = await page.evaluate(() => {
    const button = document.querySelector('button[data-pix-copy="brcode"]');
    const buttonStyle = getComputedStyle(button);
    const bodyStyle = getComputedStyle(document.body);
    return {
      buttonText: buttonStyle.color,
      buttonBackground: buttonStyle.backgroundColor,
      bodyText: bodyStyle.color,
      bodyBackground: bodyStyle.backgroundColor
    };
  });
  assert.ok(
    contrast(darkColors.buttonText, darkColors.buttonBackground) >= 4.5,
    "contraste do botão principal no tema escuro abaixo de 4.5:1"
  );
  assert.ok(
    contrast(darkColors.bodyText, darkColors.bodyBackground) >= 4.5,
    "contraste do texto no tema escuro abaixo de 4.5:1"
  );
  await page.locator("[data-theme-toggle]").click();

  await page.setViewportSize({ width: 390, height: 900 });
  await page.locator(".menu-button").click();
  assert.equal(await page.locator(".mobile-nav").isVisible(), true);
  await page.keyboard.press("Escape");
  assert.equal(await page.locator(".mobile-nav").isVisible(), false);

  assert.deepEqual(consoleErrors, [], "a página não deve registrar erros no console");
  assert.deepEqual(externalRequests, [], "a página não deve chamar terceiros");
  await context.close();
  console.log("OK: /apoiar — PIX Copia e Cola, chave, QR, feedback e responsividade validados.");
} finally {
  if (browser) await browser.close();
  await new Promise((resolve) => server.close(resolve));
  fs.rmSync(temp, { recursive: true, force: true });
}
