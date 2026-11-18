from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
MODULE_PATH = ROOT / "scripts" / "github" / "update_stars.py"
SNAPSHOT_PATH = ROOT / "public" / "github.json"

spec = importlib.util.spec_from_file_location("update_stars", MODULE_PATH)
update_stars = importlib.util.module_from_spec(spec)
spec.loader.exec_module(update_stars)

FIXED_NOW = datetime(2026, 11, 4, 12, 0, 0, tzinfo=timezone.utc)
REPO_PAYLOAD = {
    "full_name": "contabase-app/contabase",
    "stargazers_count": 42,
}


class BuildSnapshotTests(unittest.TestCase):
    def test_builds_snapshot_from_api_payload(self):
        snapshot = update_stars.build_snapshot(REPO_PAYLOAD, now=FIXED_NOW)
        self.assertEqual(
            snapshot,
            {
                "schema_version": 1,
                "repository": "contabase-app/contabase",
                "stars": 42,
                "updated_at": "2026-11-04T12:00:00Z",
            },
        )
        self.assertEqual(update_stars.validate_snapshot(snapshot), snapshot)

    def test_rejects_unexpected_repository(self):
        with self.assertRaises(update_stars.SnapshotError):
            update_stars.build_snapshot({"full_name": "other/repo", "stargazers_count": 1}, now=FIXED_NOW)

    def test_rejects_invalid_star_counts(self):
        for value in (-1, 1.5, "10", True, None):
            with self.subTest(value=value):
                with self.assertRaises(update_stars.SnapshotError):
                    update_stars.build_snapshot(
                        {"full_name": "contabase-app/contabase", "stargazers_count": value},
                        now=FIXED_NOW,
                    )

    def test_rejects_non_object_payload(self):
        with self.assertRaises(update_stars.SnapshotError):
            update_stars.build_snapshot([REPO_PAYLOAD], now=FIXED_NOW)


class ValidateSnapshotTests(unittest.TestCase):
    def test_rejects_invalid_documents(self):
        cases = [
            {},
            {"schema_version": 2, "repository": "contabase-app/contabase", "stars": 1, "updated_at": "2026-11-04T12:00:00Z"},
            {"schema_version": 1, "repository": "other/repo", "stars": 1, "updated_at": "2026-11-04T12:00:00Z"},
            {"schema_version": 1, "repository": "contabase-app/contabase", "stars": -1, "updated_at": "2026-11-04T12:00:00Z"},
            {"schema_version": 1, "repository": "contabase-app/contabase", "stars": 1, "updated_at": "ontem"},
        ]
        for case in cases:
            with self.subTest(case=case):
                with self.assertRaises(update_stars.SnapshotError):
                    update_stars.validate_snapshot(case)


class RefreshTests(unittest.TestCase):
    def test_writes_snapshot_and_skips_unchanged_count(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "github.json"
            payload = dict(REPO_PAYLOAD)

            with mock.patch.object(update_stars, "fetch_repository", return_value=payload):
                with contextlib.redirect_stdout(io.StringIO()):
                    self.assertTrue(update_stars.refresh(output, now=FIXED_NOW))
                    first = output.read_text(encoding="utf-8")
                    self.assertFalse(update_stars.refresh(output, now=FIXED_NOW))
                    second = output.read_text(encoding="utf-8")

            self.assertEqual(first, second)
            self.assertEqual(json.loads(first)["stars"], 42)
            self.assertFalse(list(Path(directory).glob("*.tmp")))

    def test_rewrites_when_star_count_changes(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "github.json"
            with mock.patch.object(update_stars, "fetch_repository", return_value=dict(REPO_PAYLOAD)):
                with contextlib.redirect_stdout(io.StringIO()):
                    update_stars.refresh(output, now=FIXED_NOW)
            payload = dict(REPO_PAYLOAD, stargazers_count=43)
            with mock.patch.object(update_stars, "fetch_repository", return_value=payload):
                with contextlib.redirect_stdout(io.StringIO()):
                    self.assertTrue(update_stars.refresh(output, now=FIXED_NOW))
            self.assertEqual(json.loads(output.read_text(encoding="utf-8"))["stars"], 43)


class CommandLineTests(unittest.TestCase):
    def test_check_accepts_valid_snapshot(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "github.json"
            update_stars.write_snapshot(output, update_stars.build_snapshot(REPO_PAYLOAD, now=FIXED_NOW))
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(update_stars.main(["--check", "--output", str(output)]), 0)

    def test_check_fails_for_missing_or_invalid_snapshot(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "github.json"
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(update_stars.main(["--check", "--output", str(output)]), 1)
                output.write_text('{"stars": 1}', encoding="utf-8")
                self.assertEqual(update_stars.main(["--check", "--output", str(output)]), 1)


class PublishedSnapshotTests(unittest.TestCase):
    def test_public_snapshot_is_valid(self):
        with SNAPSHOT_PATH.open("r", encoding="utf-8") as handle:
            snapshot = json.load(handle)
        self.assertEqual(update_stars.validate_snapshot(snapshot), snapshot)


if __name__ == "__main__":
    unittest.main()
