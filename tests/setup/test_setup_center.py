import base64
import html
import json
import os
from pathlib import Path
import re
import secrets
import stat
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]
PUBLIC = ROOT / "public"
SETUP = PUBLIC / "setup" / "index.html"
INDEX = PUBLIC / "index.html"


def read(path):
    return path.read_text(encoding="utf-8")


def code_block(document, element_id):
    match = re.search(
        r'<code id="' + re.escape(element_id) + r'"[^>]*>(.*?)</code>',
        document,
        re.DOTALL,
    )
    if not match:
        raise AssertionError("code block not found: " + element_id)
    return html.unescape(match.group(1))


def ids(document):
    return set(re.findall(r'(?<![-\w])id="([^"]+)"', document))


def values_from_env(text):
    values = {}
    for line in text.splitlines():
        match = re.match(r"^([A-Z0-9_]+)=(.*)$", line)
        if match:
            values[match.group(1)] = match.group(2).strip()
    return values


class StaticContentTests(unittest.TestCase):
    def setUp(self):
        self.index = read(INDEX)
        self.setup = read(SETUP)

    def test_home_keeps_product_and_compact_installation(self):
        self.assertIn('id="instalacao"', self.index)
        self.assertIn('href="/setup"', self.index)
        self.assertIn('id="cmd-home-install"', self.index)
        self.assertIn("https://contabase.pages.dev/beta/install.sh", self.index)
        self.assertIn("data-beta-version", self.index)
        for removed in ("panel-compose", "cmd-compose", "panel-source", "cmd-source"):
            self.assertNotIn('id="' + removed + '"', self.index)
        self.assertNotIn('class="lp-install-layout"', self.index)
        self.assertIn('class="lp-status-badge lp-status-badge--version"', self.index)
        self.assertIn("Versão:", self.index)
        self.assertIn('id="hw-title"', self.index)
        self.assertIn("Hardware recomendado", self.index)
        self.assertIn("2 vCPU", self.index)
        self.assertIn("Instale com menos etapas manuais", self.index)
        self.assertIn("Mostra apenas os métodos liberados para a sua versão", self.index)
        self.assertNotIn("Confira os requisitos antes de instalar.", self.index)
        self.assertNotIn("O comando guiado verifica o canal e a admissão", self.index)
        self.assertNotIn("Docker Bootstrap exige catálogo homologado", self.index)

    def test_public_pages_have_no_em_dash(self):
        paths = (
            INDEX,
            SETUP,
            PUBLIC / "bootstrap.html",
            PUBLIC / "404.html",
            PUBLIC / "channels" / "beta-notes.json",
            PUBLIC / "assets" / "setup.js",
            PUBLIC / "assets" / "demo-preview.js",
            PUBLIC / "assets" / "github-stars.js",
        )
        for path in paths:
            self.assertNotIn("\u2014", read(path), str(path))

    def test_cidr_uses_text_keyboard(self):
        self.assertRegex(
            self.setup,
            r'id="setup-proxy-cidr"[^>]*inputmode="text"',
        )

    def test_setup_has_all_methods_and_full_docker_flow(self):
        for element_id in (
            "metodo-guiado",
            "metodo-docker",
            "metodo-release",
            "metodo-source",
            "novidades",
            "futuro",
            "first-access-url",
            "cmd-docker-create-compose",
            "cmd-docker-create-env",
            "cmd-docker-compose",
            "cmd-docker-env",
            "cmd-docker-secrets",
            "cmd-docker-permissions-new",
            "cmd-docker-permissions-existing",
            "cmd-docker-validate",
            "cmd-docker-start",
            "cmd-docker-token",
            "cmd-docker-finalize",
            "cmd-docker-backup",
            "cmd-docker-update",
        ):
            self.assertIn('id="' + element_id + '"', self.setup)
        for text in (
            "Novidades da versão",
            "data-release-notes",
            "channels/beta-notes.json",
            "data-beta-release-link",
            "Publicada em",
            "Escolha como instalar",
            "Instalador guiado",
            "Docker Compose manual",
            "Binário Release / systemd",
            "Source legado",
            "Source Bootstrap",
            "contabase-update",
            "Não use <code>latest</code>",
            "0.0.0.0/0",
            "UID/GID <code>1000</code>",
            "sudo nano docker-compose.yml",
            "sudo nano .env.docker",
        ):
            self.assertIn(text, self.setup)

    def test_setup_has_no_inline_scripts_or_styles(self):
        for tag in re.findall(r"<script\b[^>]*>", self.setup):
            self.assertIn("src=", tag, tag)
        self.assertNotRegex(self.setup, r"\sstyle=")
        self.assertNotRegex(self.setup, r"on(?:click|load|error|change|input|submit)=")

    def test_copy_targets_exist_and_are_unique(self):
        document_ids = ids(self.setup)
        targets = re.findall(r'data-copy-target="([^"]+)"', self.setup)
        self.assertTrue(targets)
        for target in targets:
            self.assertIn(target, document_ids, target)
        self.assertEqual(len(document_ids), len(re.findall(r'(?<![-\w])id="', self.setup)))

    def test_setup_has_canonical_and_new_domain(self):
        self.assertIn('<link rel="canonical" href="https://contabase.pages.dev/setup">', self.setup)
        self.assertIn('property="og:url" content="https://contabase.pages.dev/setup"', self.setup)
        self.assertNotIn("get-contabase.pages.dev", self.setup)

    def test_active_public_files_do_not_use_legacy_domain(self):
        files = (
            INDEX,
            SETUP,
            PUBLIC / "bootstrap.html",
            PUBLIC / "404.html",
            PUBLIC / "assets" / "site.js",
            PUBLIC / "assets" / "setup.js",
            PUBLIC / "assets" / "channel.js",
            PUBLIC / "sitemap.xml",
            PUBLIC / "robots.txt",
        )
        for path in files:
            self.assertNotIn("get-contabase.pages.dev", read(path), str(path))
        config = read(PUBLIC / "assets" / "site-config.js")
        self.assertIn('activeOrigin: "https://contabase.pages.dev"', config)
        self.assertIn('legacyOrigin: "https://get-contabase.pages.dev"', config)

    def test_headers_cover_setup_and_404(self):
        headers = read(PUBLIC / "_headers")
        self.assertIn("/setup\n", headers)
        self.assertIn("/setup/*\n", headers)
        self.assertIn("/404.html\n", headers)
        for block in headers.split("\n\n"):
            if block.startswith("/setup") or block.startswith("/404.html"):
                self.assertIn("Content-Security-Policy:", block)
                self.assertIn("form-action 'none'", block)
                self.assertIn("frame-ancestors 'none'", block)

    def test_sitemap_and_robots_use_new_domain(self):
        sitemap = read(PUBLIC / "sitemap.xml")
        robots = read(PUBLIC / "robots.txt")
        self.assertIn("https://contabase.pages.dev/", sitemap)
        self.assertIn("https://contabase.pages.dev/setup", sitemap)
        self.assertIn("https://contabase.pages.dev/sitemap.xml", robots)
        self.assertNotIn("get-contabase.pages.dev", sitemap + robots)

    def test_manifest_is_a_valid_beta_and_drives_names(self):
        manifest = json.loads(read(PUBLIC / "channels" / "beta.json"))
        self.assertEqual(manifest["schema_version"], 1)
        self.assertEqual(manifest["channel"], "beta")
        self.assertEqual(manifest["release_type"], "beta")
        self.assertRegex(manifest["version"], r"^v\d+\.\d+\.\d+-beta\.\d+$")
        self.assertIn("display_name", manifest)
        self.assertIn("next_display_name", manifest)
        stable = json.loads(read(PUBLIC / "channels" / "stable.json"))
        self.assertIn("display_name", stable)

    def test_channel_fields_drive_names_and_dates(self):
        channel = read(PUBLIC / "assets" / "channel.js")
        site = read(PUBLIC / "assets" / "site.js")
        setup = read(PUBLIC / "assets" / "setup.js")
        self.assertIn("next_display_name", channel)
        self.assertIn("displayName", channel)
        self.assertIn("dateLabel", channel)
        self.assertIn("data-stable-date", site)
        self.assertIn("data-release-version", setup)
        self.assertIn("releaseNotesManifest", read(PUBLIC / "assets" / "site-config.js"))
        self.assertIn("data-beta-date", self.setup)

    def test_setup_js_has_version_gate_and_safe_configurator(self):
        script = read(PUBLIC / "assets" / "setup.js")
        for text in (
            "data-version-dependent",
            "betaFailed",
            "setCopyEnabled(\"cmd-docker-compose\", Boolean(beta))",
            '"127.0.0.1/32"',
            "0.0.0.0/0",
            "composeText",
            "envText",
            "isPrivateIPv4",
            "isValidDomain",
            "parsePrivateCidr",
        ):
            self.assertIn(text, script)
        self.assertNotIn("localStorage", script)
        self.assertNotIn("eval(", script)
        self.assertNotIn("new Function", script)

    def test_setup_contains_no_real_secret_looking_values(self):
        script = read(PUBLIC / "assets" / "setup.js")
        self.assertIn("CONTABASE_SETUP_TOKEN=__PREENCHA_LOCALMENTE__", script)
        self.assertNotRegex(self.setup, r"\b[0-9a-f]{64}\b")
        self.assertNotRegex(self.setup, r"AUTH_ENCRYPTION_KEY=[A-Za-z0-9+/]{20,}={0,2}")
        self.assertNotRegex(self.setup, r"SECURITY_MASTER_KEY=[0-9a-f]{32}")


class SecretGeneratorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.script = code_block(read(SETUP), "cmd-docker-secrets")

    def run_script(self, directory):
        return subprocess.run(
            ["bash", "-c", self.script],
            cwd=directory,
            capture_output=True,
            text=True,
            timeout=30,
        )

    def assert_secure_values(self, text):
        values = values_from_env(text)
        token = values["CONTABASE_SETUP_TOKEN"]
        auth = values["AUTH_ENCRYPTION_KEY"]
        master = values["SECURITY_MASTER_KEY"]
        self.assertGreaterEqual(len(token), 32)
        self.assertFalse(token.startswith("__"))
        self.assertEqual(len(base64.b64decode(auth, validate=True)), 32)
        self.assertRegex(master, r"^[0-9a-f]{32}$")
        return values

    def test_generates_missing_secrets_without_printing_values(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / ".env.docker"
            path.write_text(
                "APP_ENV=production\n"
                "PORT=8080\n"
                "CONTABASE_SETUP_TOKEN=__PREENCHA_LOCALMENTE__\n"
                "AUTH_ENCRYPTION_KEY=__PREENCHA_LOCALMENTE__\n"
                "SECURITY_MASTER_KEY=__PREENCHA_LOCALMENTE__\n"
                "# keep this comment\n",
                encoding="utf-8",
            )
            result = self.run_script(directory)
            self.assertEqual(result.returncode, 0, result.stderr)
            text = path.read_text(encoding="utf-8")
            values = self.assert_secure_values(text)
            self.assertIn("APP_ENV=production", text)
            self.assertIn("PORT=8080", text)
            self.assertIn("# keep this comment", text)
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
            for value in values.values():
                self.assertNotIn(value, result.stdout)
                self.assertNotIn(value, result.stderr)
            self.assertIn("Nenhum valor foi exibido.", result.stdout)

    def test_preserves_valid_existing_secrets(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / ".env.docker"
            token = secrets.token_hex(32)
            auth = base64.b64encode(secrets.token_bytes(32)).decode("ascii")
            master = secrets.token_hex(16)
            original = (
                "CONTABASE_SETUP_TOKEN=" + token + "\n"
                "AUTH_ENCRYPTION_KEY=" + auth + "\n"
                "SECURITY_MASTER_KEY=" + master + "\n"
            )
            path.write_text(original, encoding="utf-8")
            result = self.run_script(directory)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(path.read_text(encoding="utf-8"), original)
            self.assertIn("preservado", result.stdout)
            for value in (token, auth, master):
                self.assertNotIn(value, result.stdout)

    def test_replaces_invalid_values(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / ".env.docker"
            path.write_text(
                "CONTABASE_SETUP_TOKEN=short\n"
                "AUTH_ENCRYPTION_KEY=not-base64\n"
                "SECURITY_MASTER_KEY=xyz\n",
                encoding="utf-8",
            )
            result = self.run_script(directory)
            self.assertEqual(result.returncode, 0, result.stderr)
            values = self.assert_secure_values(path.read_text(encoding="utf-8"))
            self.assertNotEqual(values["CONTABASE_SETUP_TOKEN"], "short")
            self.assertNotEqual(values["AUTH_ENCRYPTION_KEY"], "not-base64")
            self.assertNotEqual(values["SECURITY_MASTER_KEY"], "xyz")

    def test_rejects_duplicate_keys_without_writing(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / ".env.docker"
            original = "CONTABASE_SETUP_TOKEN=a\nCONTABASE_SETUP_TOKEN=b\n"
            path.write_text(original, encoding="utf-8")
            result = self.run_script(directory)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("duplicada", result.stderr)
            self.assertEqual(path.read_text(encoding="utf-8"), original)

    def test_rejects_missing_file_and_symlink(self):
        with tempfile.TemporaryDirectory() as directory:
            result = self.run_script(directory)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(".env.docker", result.stderr)

            target = Path(directory) / "target.env"
            target.write_text("APP_ENV=production\n", encoding="utf-8")
            link = Path(directory) / ".env.docker"
            link.symlink_to(target)
            result = self.run_script(directory)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("symlink", result.stderr)
            self.assertEqual(target.read_text(encoding="utf-8"), "APP_ENV=production\n")


class TokenRemovalTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.finalize = code_block(read(SETUP), "cmd-docker-finalize")
        # Execute the same script locally without sudo, simulating a non-root terminal.
        cls.script = cls.finalize.split("sudo docker compose up", 1)[0].replace("sudo python3 -", "python3 -", 1)

    def test_finalization_requires_administrative_privileges(self):
        self.assertTrue(self.finalize.startswith("cd ~/contabase\nsudo python3 -"))
        self.assertIn("sudo python3 -", self.finalize)
        self.assertIn("sudo docker compose up -d --force-recreate", self.finalize)
        self.assertNotIn("--build", self.finalize)
        self.assertNotRegex(self.finalize, r"(?m)^(?!sudo )docker compose")
        self.assertIn("dono root e permissão <code>0600</code>", read(SETUP))

    def run_script(self, directory):
        return subprocess.run(
            ["bash", "-c", self.script],
            cwd=directory,
            capture_output=True,
            text=True,
            timeout=30,
        )

    def test_removes_token_and_is_idempotent(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / ".env.docker"
            token = secrets.token_hex(32)
            path.write_text(
                "APP_ENV=production\n"
                "CONTABASE_SETUP_TOKEN=" + token + "\n"
                "AUTH_ENCRYPTION_KEY=" + base64.b64encode(secrets.token_bytes(32)).decode("ascii") + "\n"
                "SECURITY_MASTER_KEY=" + secrets.token_hex(16) + "\n",
                encoding="utf-8",
            )
            result = self.run_script(directory)
            self.assertEqual(result.returncode, 0, result.stderr)
            text = path.read_text(encoding="utf-8")
            self.assertNotIn("CONTABASE_SETUP_TOKEN=" + token, text)
            self.assertIn("# CONTABASE_SETUP_TOKEN removido", text)
            self.assertIn("APP_ENV=production", text)
            self.assertIn("AUTH_ENCRYPTION_KEY=", text)
            self.assertIn("SECURITY_MASTER_KEY=", text)
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
            self.assertNotIn(token, result.stdout)

            before = path.read_text(encoding="utf-8")
            second = self.run_script(directory)
            self.assertEqual(second.returncode, 0, second.stderr)
            self.assertEqual(path.read_text(encoding="utf-8"), before)
            self.assertIn("Nenhum token ativo", second.stdout)


class BootstrapDomainTests(unittest.TestCase):
    def test_generated_wrappers_use_machine_origin_and_checksums(self):
        for name in ("install.sh", "beta/install.sh"):
            text = read(PUBLIC / name)
            self.assertIn('CHANNEL_BASE="https://get-contabase.pages.dev"', text)
            self.assertNotIn("https://contabase.pages.dev", text)
            self.assertIn('"$CHANNEL_BASE/bootstrap/$name"', text)
            self.assertRegex(text, r"download contract\.py [0-9a-f]{64}")
            self.assertRegex(text, r"download transport\.py [0-9a-f]{64}")
            self.assertRegex(text, r"download engine\.py [0-9a-f]{64}")

    def test_generator_is_in_sync(self):
        result = subprocess.run(
            [sys.executable, "scripts/bootstrap/generate.py", "--check"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_transport_allows_only_machine_origin(self):
        text = read(PUBLIC / "bootstrap" / "transport.py")
        self.assertIn("SITE = 'https://get-contabase.pages.dev'", text)
        self.assertIn("'get-contabase.pages.dev':", text)
        self.assertNotIn("'contabase.pages.dev':", text)


if __name__ == "__main__":
    unittest.main()
