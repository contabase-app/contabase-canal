from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
MODULE_PATH = ROOT / "scripts" / "github" / "update_release_notes.py"
SNAPSHOT_PATH = ROOT / "public" / "channels" / "beta-notes.json"
CHANNELS = ROOT / "public" / "channels"

spec = importlib.util.spec_from_file_location("update_release_notes", MODULE_PATH)
update_release_notes = importlib.util.module_from_spec(spec)
spec.loader.exec_module(update_release_notes)

BODY = """- **v1.0.0-beta.7 — prerelease publicada em 1 de novembro de 2026** — *Cancelamentos e estornos*

  A Beta 7 conclui o ciclo de Investimentos com **recibos imutáveis**.

  **Atualização:** `v1.0.0-beta.6` → `v1.0.0-beta.7`. Faça backup antes.

  Veja as [notas da versão](docs/releases/v1.0.0-beta.7.md).
"""

RELEASE = {
    "tag_name": "v1.0.0-beta.7",
    "name": "ContaBase v1.0.0-beta.7",
    "body": BODY,
    "html_url": "https://github.com/contabase-app/contabase/releases/tag/v1.0.0-beta.7",
    "published_at": "2026-11-01T23:09:58Z",
}


class ParseBodyTests(unittest.TestCase):
    def test_parses_headline_labels_and_skips_link_paragraph(self):
        headline, items = update_release_notes.parse_release_body(BODY)
        self.assertIn("v1.0.0-beta.7", headline)
        self.assertNotIn("**", headline)
        self.assertEqual(len(items), 2)
        self.assertEqual(items[0]["label"], "")
        self.assertIn("recibos imutáveis", items[0]["text"])
        self.assertEqual(items[1]["label"], "Atualização")
        self.assertTrue(items[1]["text"].startswith("v1.0.0-beta.6"))

    def test_strips_inline_markdown(self):
        self.assertEqual(
            update_release_notes.strip_inline_markdown("Veja `a` e **b** em [c](https://x)."),
            "Veja a e b em c.",
        )

    def test_normalizes_em_dashes(self):
        headline, items = update_release_notes.parse_release_body(BODY)
        self.assertNotIn("\u2014", headline)
        self.assertEqual(headline, "v1.0.0-beta.7, prerelease publicada em 1 de novembro de 2026, Cancelamentos e estornos")
        for item in items:
            self.assertNotIn("\u2014", item["text"])
        self.assertEqual(update_release_notes.strip_inline_markdown("a \u2014 b"), "a, b")

    def test_empty_body_returns_no_content(self):
        self.assertEqual(update_release_notes.parse_release_body("  \n\n"), ("", []))


class BuildSnapshotTests(unittest.TestCase):
    def test_builds_snapshot(self):
        snapshot = update_release_notes.build_snapshot(RELEASE, "beta", "v1.0.0-beta.7")
        self.assertEqual(snapshot["schema_version"], 1)
        self.assertEqual(snapshot["channel"], "beta")
        self.assertEqual(snapshot["version"], "v1.0.0-beta.7")
        self.assertEqual(snapshot["title"], "ContaBase v1.0.0-beta.7")
        self.assertEqual(snapshot["html_url"], RELEASE["html_url"])
        self.assertEqual(snapshot["published_at"], RELEASE["published_at"])
        self.assertGreater(len(snapshot["items"]), 0)
        self.assertEqual(update_release_notes.validate_snapshot(snapshot), snapshot)

    def test_rejects_tag_mismatch(self):
        with self.assertRaises(update_release_notes.NotesError):
            update_release_notes.build_snapshot(RELEASE, "beta", "v1.0.0-beta.8")

    def test_rejects_release_without_notes(self):
        with self.assertRaises(update_release_notes.NotesError):
            update_release_notes.build_snapshot(dict(RELEASE, body="  "), "beta", "v1.0.0-beta.7")


class ValidateSnapshotTests(unittest.TestCase):
    def test_rejects_invalid_documents(self):
        valid = update_release_notes.build_snapshot(RELEASE, "beta", "v1.0.0-beta.7")
        cases = [
            {},
            dict(valid, schema_version=2),
            dict(valid, channel="nightly"),
            dict(valid, version="latest"),
            dict(valid, html_url="javascript:alert(1)"),
            dict(valid, items="x"),
            dict(valid, items=[{"label": 1, "text": "x"}]),
        ]
        for case in cases:
            with self.subTest(case=case):
                with self.assertRaises(update_release_notes.NotesError):
                    update_release_notes.validate_snapshot(case)


class ChannelTests(unittest.TestCase):
    def write_manifest(self, directory: Path, name: str, version: str | None) -> None:
        (directory / name).write_text(json.dumps({"version": version}), encoding="utf-8")

    def test_beta_is_the_default_even_when_stable_is_published(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            self.write_manifest(path, "stable.json", "v1.2.3")
            self.write_manifest(path, "beta.json", "v1.3.0-beta.1")
            self.assertEqual(update_release_notes.select_channel(path), "v1.3.0-beta.1")
            self.assertEqual(update_release_notes.select_channel(path, "beta"), "v1.3.0-beta.1")

    def test_reads_stable_when_requested(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            self.write_manifest(path, "stable.json", "v1.2.3")
            self.write_manifest(path, "beta.json", "v1.3.0-beta.1")
            self.assertEqual(update_release_notes.select_channel(path, "stable"), "v1.2.3")

    def test_rejects_invalid_versions_and_unknown_channel(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            self.write_manifest(path, "stable.json", "stable")
            self.write_manifest(path, "beta.json", "latest")
            with self.assertRaises(update_release_notes.NotesError):
                update_release_notes.select_channel(path)
            with self.assertRaises(update_release_notes.NotesError):
                update_release_notes.select_channel(path, "nightly")


class RefreshTests(unittest.TestCase):
    def channels(self, directory: Path) -> Path:
        channels = directory / "channels"
        channels.mkdir()
        (channels / "beta.json").write_text(
            json.dumps({"version": RELEASE["tag_name"]}), encoding="utf-8")
        return channels

    def test_writes_snapshot_and_skips_unchanged_notes(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            output = base / "beta-notes.json"
            channels = self.channels(base)
            fake = mock.Mock(return_value=dict(RELEASE))
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertTrue(update_release_notes.refresh(output, channels, "beta", fetch=fake))
                first = output.read_text(encoding="utf-8")
                self.assertFalse(update_release_notes.refresh(output, channels, "beta", fetch=fake))
                second = output.read_text(encoding="utf-8")
            self.assertEqual(first, second)
            self.assertFalse(list(base.glob("*.tmp")))

    def test_rewrites_when_notes_change(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            output = base / "beta-notes.json"
            channels = self.channels(base)
            with contextlib.redirect_stdout(io.StringIO()):
                update_release_notes.refresh(output, channels, "beta", fetch=lambda tag, token: dict(RELEASE))
                changed = dict(RELEASE, body=BODY.replace("recibos imutáveis", "recibos atualizados"))
                self.assertTrue(update_release_notes.refresh(output, channels, "beta", fetch=lambda tag, token: changed))
            self.assertIn("recibos atualizados", output.read_text(encoding="utf-8"))


class CommandLineTests(unittest.TestCase):
    def test_check_accepts_valid_snapshot(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "beta-notes.json"
            snapshot = update_release_notes.build_snapshot(RELEASE, "beta", "v1.0.0-beta.7")
            update_release_notes.write_snapshot(output, snapshot)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(update_release_notes.main(["--check", "--output", str(output)]), 0)

    def test_check_fails_for_invalid_snapshot(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "beta-notes.json"
            output.write_text('{"version": "latest"}', encoding="utf-8")
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(update_release_notes.main(["--check", "--output", str(output)]), 1)


class PublishedSnapshotTests(unittest.TestCase):
    def test_public_snapshot_is_valid(self):
        with SNAPSHOT_PATH.open("r", encoding="utf-8") as handle:
            snapshot = json.load(handle)
        self.assertEqual(update_release_notes.validate_snapshot(snapshot), snapshot)
        self.assertEqual(snapshot["channel"], "beta")
        self.assertEqual(snapshot["version"], json.loads((CHANNELS / "beta.json").read_text())["version"])


if __name__ == "__main__":
    unittest.main()
