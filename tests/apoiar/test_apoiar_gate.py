import binascii
import importlib.util
import json
import shutil
import struct
import tempfile
import unittest
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "support" / "apoiar.py"
REAL_QR = ROOT / "site" / "apoiar" / "pix-qr.png"
REAL_CONFIG = ROOT / "site" / "apoiar" / "config.json"
REAL_PAYLOAD = (
    "00020101021126820014br.gov.bcb.pix0136a61c7a2e-8496-4e6c-91b2-ff80571ea252"
    "0220Doacao ContaBase APP5204000053039865802BR5924Alpes Data | V. Faustino"
    "6008CAMPINAS62070503***63049546"
)
REAL_KEY = "a61c7a2e-8496-4e6c-91b2-ff80571ea252"
REAL_DESCRIPTION = "Doação ContaBase APP"

spec = importlib.util.spec_from_file_location("contabase_apoiar", SCRIPT)
apoiar = importlib.util.module_from_spec(spec)
assert spec.loader is not None
spec.loader.exec_module(apoiar)
pix_brcode = apoiar.pix_brcode


def png_bytes(width=160, height=160):
    def chunk(kind, payload):
        return (
            struct.pack(">I", len(payload))
            + kind
            + payload
            + struct.pack(">I", binascii.crc32(kind + payload) & 0xFFFFFFFF)
        )

    raw = b"".join(b"\x00" + (b"\x00\x00\x00" * width) for _ in range(height))
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw, 9))
        + chunk(b"IEND", b"")
    )


def with_crc(body):
    return body + "%04X" % apoiar.crc16_ccitt_false(body)


def replace_payload(payload, old, new):
    assert len(old) == len(new)
    assert old in payload
    body = payload[:-4].replace(old, new, 1)
    return with_crc(body)


def real_config(qr_path):
    config = json.loads(REAL_CONFIG.read_text(encoding="utf-8"))
    config["pix"]["qr_image"] = str(qr_path)
    return config


def write_config(root, qr_path, config=None):
    path = root / "config.test.json"
    path.write_text(json.dumps(config or real_config(qr_path)), encoding="utf-8")
    return path


class ValidationTests(unittest.TestCase):
    def test_github_sponsors_validation(self):
        self.assertEqual(
            apoiar.validate_github_sponsors("https://github.com/sponsors/contabase-app"),
            "https://github.com/sponsors/contabase-app",
        )
        for value in (
            "http://github.com/sponsors/contabase-app",
            "https://github.com/contabase-app",
            "https://github.com/sponsors/example",
            "https://github.com/sponsors/contabase-app?tab=one",
            "https://user:pass@github.com/sponsors/contabase-app",
        ):
            with self.subTest(value=value):
                with self.assertRaises(apoiar.ApoiarError):
                    apoiar.validate_github_sponsors(value)

    def test_pix_key_validation(self):
        self.assertEqual(apoiar.validate_pix_key(REAL_KEY), REAL_KEY)
        for value in ("", "exemplo@contabase.test", "00000000000", "chave\nquebrada", "{{PIX}}"):
            with self.subTest(value=repr(value)):
                with self.assertRaises(apoiar.ApoiarError):
                    apoiar.validate_pix_key(value)

    def test_real_br_code_is_valid_and_matches_the_qr(self):
        payload = pix_brcode.decode_qr_payload(REAL_QR.read_bytes())
        self.assertEqual(payload, REAL_PAYLOAD)
        self.assertEqual(
            pix_brcode.validate_br_code(payload, REAL_KEY, REAL_DESCRIPTION),
            {
                "key": REAL_KEY,
                "description": "Doacao ContaBase APP",
                "holder": "Alpes Data | V. Faustino",
                "city": "CAMPINAS",
                "txid": "***",
                "crc": "9546",
            },
        )
        self.assertEqual(apoiar.crc16_ccitt_false(payload[:-4]), 0x9546)
        self.assertNotIn("540", payload)

    def test_br_code_rejects_tampered_crc(self):
        for value in (REAL_PAYLOAD[:-4] + "0000", REAL_PAYLOAD[:-1] + "0"):
            with self.subTest(value=value):
                with self.assertRaises(apoiar.ApoiarError):
                    apoiar.validate_pix_br_code(value, REAL_KEY, REAL_DESCRIPTION)

    def test_br_code_rejects_a_different_key(self):
        other_key = "b61c7a2e-8496-4e6c-91b2-ff80571ea252"
        payload = replace_payload(REAL_PAYLOAD, REAL_KEY, other_key)
        with self.assertRaises(apoiar.ApoiarError):
            apoiar.validate_pix_br_code(payload, REAL_KEY, REAL_DESCRIPTION)
        self.assertEqual(
            apoiar.validate_pix_br_code(payload, other_key, REAL_DESCRIPTION), payload
        )

    def test_br_code_rejects_wrong_description(self):
        with self.assertRaises(apoiar.ApoiarError):
            apoiar.validate_pix_br_code(REAL_PAYLOAD, REAL_KEY, "Outra descrição")

    def test_br_code_rejects_a_fixed_amount(self):
        body = REAL_PAYLOAD[:-4].replace("5802BR", "5405100005802BR", 1)
        payload = with_crc(body)
        with self.assertRaises(apoiar.ApoiarError):
            apoiar.validate_pix_br_code(payload, REAL_KEY, REAL_DESCRIPTION)

    def test_br_code_rejects_controls_and_placeholder_text(self):
        for value in (
            REAL_PAYLOAD[:20] + "\n" + REAL_PAYLOAD[21:],
            REAL_PAYLOAD.replace("CAMPINAS", "exemplo "),
            "",
        ):
            with self.subTest(value=repr(value)):
                with self.assertRaises(apoiar.ApoiarError):
                    apoiar.validate_pix_br_code(value, REAL_KEY, REAL_DESCRIPTION)

    def test_crc16_matches_bcb_algorithm(self):
        # CRC-16/CCITT-FALSE do catálogo: "123456789" -> 0x29B1
        self.assertEqual(apoiar.crc16_ccitt_false("123456789"), 0x29B1)

    def test_supporter_requires_consent(self):
        with self.assertRaises(apoiar.ApoiarError):
            apoiar.validate_supporters([{"name": "Pessoa"}])
        supporters = apoiar.validate_supporters(
            [{"name": "Pessoa", "consent": True, "url": "https://example.org/pessoa"}]
        )
        self.assertEqual(supporters[0]["name"], "Pessoa")


class RenderingTests(unittest.TestCase):
    def test_preview_contains_no_payment_destination(self):
        page = apoiar.render_page(ROOT, preview=True)
        self.assertIn("Prévia local.", page)
        self.assertIn('aria-disabled="true"', page)
        self.assertIn("Destino em confirmação", page)
        self.assertNotIn("https://github.com/sponsors/", page)
        self.assertNotIn('id="apoiar-pix-key"', page)
        self.assertNotIn('id="apoiar-pix-brcode"', page)
        self.assertNotIn('name="robots" content="index', page)
        self.assertNotIn('rel="canonical"', page)
        self.assertNotIn("{{", page)

    def test_active_render_contains_configured_destinations(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "site").mkdir()
            shutil.copytree(ROOT / "site" / "apoiar", root / "site" / "apoiar")
            qr = root / "pix-qr.png"
            qr.write_bytes(REAL_QR.read_bytes())
            config_path = write_config(root, qr)
            config = apoiar.read_config(config_path)
            page = apoiar.render_page(root, config=config, preview=False)
            self.assertIn("https://github.com/sponsors/contabase-app", page)
            self.assertIn(
                f'<code class="apoiar-pix-code apoiar-pix-code--brcode" '
                f'id="apoiar-pix-brcode" tabindex="-1">{REAL_PAYLOAD}</code>',
                page,
            )
            self.assertIn(
                f'<code class="apoiar-pix-code" id="apoiar-pix-key" '
                f'tabindex="-1">{REAL_KEY}</code>',
                page,
            )
            self.assertIn("Copiar PIX Copia e Cola", page)
            self.assertIn("Copiar chave PIX", page)
            self.assertNotIn("Copiar código PIX", page)
            self.assertNotIn("Ver código completo", page)
            self.assertNotIn('<details class="apoiar-brcode"', page)
            self.assertEqual(page.count('class="apoiar-pix-field"'), 2)
            self.assertIn('id="apoiar-brcode-feedback"', page)
            self.assertIn('id="apoiar-key-feedback"', page)
            self.assertIn('aria-live="polite"', page)
            self.assertIn("/assets/apoiar.js", page)
            self.assertNotIn("landing.js", page)
            self.assertIn("PIX Copia e Cola", page)
            self.assertIn("PIX — Contribuição única", page)
            self.assertIn("Descrição: Doação ContaBase APP", page)
            self.assertIn("/apoiar/pix-qr.png", page)
            self.assertIn('rel="canonical" href="https://contabase.pages.dev/apoiar"', page)
            self.assertIn("Apoie o ContaBase", page)
            self.assertNotIn("Destino em confirmação", page)
            self.assertNotIn("Comando copiado.", page)
            self.assertNotIn("{{", page)
            self.assertEqual(page.count(REAL_PAYLOAD), 1)


class ArtifactTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        shutil.copytree(ROOT / "site" / "apoiar", self.root / "site" / "apoiar")
        (self.root / "public").mkdir()
        (self.root / "public" / "assets").mkdir()
        (self.root / "public" / "sitemap.xml").write_text(
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
            "  <url><loc>https://contabase.pages.dev/</loc></url>\n"
            "</urlset>\n",
            encoding="utf-8",
        )
        (self.root / "public" / "_headers").write_text(
            "/*\n  X-Content-Type-Options: nosniff\n",
            encoding="utf-8",
        )

    def tearDown(self):
        self.temp.cleanup()

    def test_enable_and_disable_roundtrip(self):
        qr = self.root / "pix-qr.png"
        qr.write_bytes(REAL_QR.read_bytes())
        config_path = write_config(self.root, qr)
        paths = apoiar.generated_paths(self.root)

        apoiar.enable(self.root, config_path)
        self.assertTrue(paths["page"].exists())
        self.assertTrue(paths["qr"].exists())
        self.assertTrue(paths["css"].exists())
        self.assertTrue(paths["js"].exists())
        self.assertIn(apoiar.PAGE_URL, paths["sitemap"].read_text(encoding="utf-8"))
        self.assertIn(apoiar.HEADERS_START, paths["headers"].read_text(encoding="utf-8"))
        self.assertEqual(apoiar.check_active(self.root, paths), [])
        page = paths["page"].read_text(encoding="utf-8")
        self.assertIn(REAL_PAYLOAD, page)
        self.assertIn(REAL_KEY, page)
        script = paths["js"].read_text(encoding="utf-8")
        self.assertIn("PIX Copia e Cola copiado!", script)
        self.assertIn("Chave PIX copiada!", script)
        self.assertIn("Não foi possível copiar. Selecione e copie manualmente.", script)
        self.assertNotIn("innerHTML", script)

        apoiar.disable(self.root)
        self.assertFalse(paths["page"].exists())
        self.assertFalse(paths["qr"].exists())
        self.assertFalse(paths["css"].exists())
        self.assertFalse(paths["js"].exists())
        self.assertNotIn(apoiar.PAGE_URL, paths["sitemap"].read_text(encoding="utf-8"))
        self.assertNotIn(apoiar.HEADERS_START, paths["headers"].read_text(encoding="utf-8"))
        self.assertEqual(apoiar.check_inactive(self.root, paths), [])

    def test_config_rejects_br_code_that_does_not_match_the_qr(self):
        qr = self.root / "pix-qr.png"
        qr.write_bytes(REAL_QR.read_bytes())
        config = real_config(qr)
        other_key = "b61c7a2e-8496-4e6c-91b2-ff80571ea252"
        config["pix"]["key"] = other_key
        config["pix"]["br_code"] = replace_payload(REAL_PAYLOAD, REAL_KEY, other_key)
        config_path = write_config(self.root, qr, config)
        with self.assertRaises(apoiar.ApoiarError) as captured:
            apoiar.read_config(config_path)
        self.assertIn("não corresponde ao conteúdo do QR Code", str(captured.exception))

    def test_inactive_check_detects_reference(self):
        paths = apoiar.generated_paths(self.root)
        (self.root / "public" / "index.html").write_text(
            '<a href="/apoiar">Apoiar o projeto</a>', encoding="utf-8"
        )
        errors = apoiar.check_inactive(self.root, paths)
        self.assertTrue(any("/apoiar" in error for error in errors))

    def test_sitemap_and_headers_are_idempotent(self):
        sitemap = (self.root / "public" / "sitemap.xml").read_text(encoding="utf-8")
        once = apoiar.inject_sitemap(sitemap)
        twice = apoiar.inject_sitemap(once)
        self.assertEqual(once, twice)
        self.assertEqual(once.count(apoiar.SITEMAP_START), 1)
        removed, changed = apoiar.remove_marked_block(
            twice, apoiar.SITEMAP_START, apoiar.SITEMAP_END
        )
        self.assertTrue(changed)
        self.assertNotIn(apoiar.PAGE_URL, removed)

        headers = (self.root / "public" / "_headers").read_text(encoding="utf-8")
        headers_once = apoiar.inject_headers(headers)
        headers_twice = apoiar.inject_headers(headers_once)
        self.assertEqual(headers_once, headers_twice)
        self.assertEqual(headers_once.count(apoiar.HEADERS_START), 1)

    def test_enable_rejects_example_config(self):
        example = self.root / "config.example.json"
        example.write_text(
            json.dumps(
                {
                    "schema_version": 1,
                    "github_sponsors": "https://github.com/sponsors/contabase-app",
                    "pix": {
                        "key": "apoio@contabase.test",
                        "qr_image": str(self.root / "pix-qr.png"),
                    },
                    "supporters": [],
                }
            ),
            encoding="utf-8",
        )
        with self.assertRaises(apoiar.ApoiarError):
            apoiar.read_config(example)

    def test_only_approved_png_geometry_is_accepted(self):
        path = self.root / "pix-qr.png"
        path.write_bytes(png_bytes())
        _, width, height = apoiar.validate_qr_image(path)
        self.assertEqual((width, height), (160, 160))
        path.write_bytes(b"not a png")
        with self.assertRaises(apoiar.ApoiarError):
            apoiar.validate_qr_image(path)


class CurrentArtifactTests(unittest.TestCase):
    def test_current_public_artifact_is_consistent(self):
        paths = apoiar.generated_paths(ROOT)
        if paths["page"].exists():
            self.assertEqual(apoiar.check_active(ROOT, paths), [])
        else:
            self.assertEqual(apoiar.check_inactive(ROOT, paths), [])


if __name__ == "__main__":
    unittest.main()
