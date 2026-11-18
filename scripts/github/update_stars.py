#!/usr/bin/env python3
"""Refresh the public GitHub star snapshot served by the landing page.

The website never calls api.github.com. The browser reads a same-origin
snapshot at public/github.json, and this script (run daily by the
"GitHub stars snapshot" workflow) is the only part that talks to GitHub.

Usage:
    python3 scripts/github/update_stars.py                 # refresh snapshot
    python3 scripts/github/update_stars.py --check         # validate file only
    GITHUB_TOKEN=... python3 scripts/github/update_stars.py
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

REPOSITORY = "contabase-app/contabase"
API_URL = "https://api.github.com/repos/" + REPOSITORY
SCHEMA_VERSION = 1
ROOT = Path(__file__).resolve().parents[2]
DEFAULT_OUTPUT = ROOT / "public" / "github.json"
USER_AGENT = "contabase-canal-stars/1"


class SnapshotError(RuntimeError):
    """Raised when GitHub data or the local snapshot is not valid."""


def utc_timestamp(now: datetime | None = None) -> str:
    moment = now or datetime.now(timezone.utc)
    return moment.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def validate_snapshot(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise SnapshotError("snapshot deve ser um objeto JSON")
    if value.get("schema_version") != SCHEMA_VERSION:
        raise SnapshotError("schema_version inválido")
    if value.get("repository") != REPOSITORY:
        raise SnapshotError("repository inesperado no snapshot")
    stars = value.get("stars")
    if isinstance(stars, bool) or not isinstance(stars, int) or stars < 0:
        raise SnapshotError("stars deve ser um inteiro não negativo")
    updated_at = value.get("updated_at")
    if not isinstance(updated_at, str) or not updated_at.endswith("Z"):
        raise SnapshotError("updated_at deve ser um timestamp UTC")
    try:
        datetime.fromisoformat(updated_at.replace("Z", "+00:00"))
    except ValueError as error:
        raise SnapshotError("updated_at inválido") from error
    return value


def build_snapshot(repo_data: Any, now: datetime | None = None) -> dict[str, Any]:
    if not isinstance(repo_data, dict):
        raise SnapshotError("resposta da API deve ser um objeto JSON")
    if repo_data.get("full_name") != REPOSITORY:
        raise SnapshotError("full_name inesperado na resposta da API")
    stars = repo_data.get("stargazers_count")
    if isinstance(stars, bool) or not isinstance(stars, int) or stars < 0:
        raise SnapshotError("stargazers_count inválido na resposta da API")
    return {
        "schema_version": SCHEMA_VERSION,
        "repository": REPOSITORY,
        "stars": stars,
        "updated_at": utc_timestamp(now),
    }


def load_snapshot(path: Path) -> dict[str, Any] | None:
    try:
        with path.open("r", encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return None


def write_snapshot(path: Path, snapshot: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(snapshot, indent=2) + "\n", encoding="utf-8")
    os.replace(temporary, path)


def fetch_repository(api_url: str = API_URL, token: str | None = None, timeout: float = 30.0) -> dict[str, Any]:
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": USER_AGENT,
    }
    if token:
        headers["Authorization"] = "Bearer " + token
    request = urllib.request.Request(api_url, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        raise SnapshotError(f"GitHub respondeu HTTP {error.code}") from error
    except urllib.error.URLError as error:
        raise SnapshotError(f"falha ao consultar o GitHub: {error.reason}") from error
    except ValueError as error:
        raise SnapshotError("resposta da API não é JSON válido") from error
    return payload


def refresh(output: Path, api_url: str = API_URL, token: str | None = None, now: datetime | None = None) -> bool:
    snapshot = build_snapshot(fetch_repository(api_url, token), now=now)
    existing = load_snapshot(output)
    if existing is not None:
        try:
            validate_snapshot(existing)
        except SnapshotError:
            existing = None
    if existing is not None and existing.get("stars") == snapshot["stars"]:
        print(f"Sem alterações: {snapshot['stars']} estrelas.")
        return False
    write_snapshot(output, snapshot)
    print(f"Snapshot atualizado: {snapshot['stars']} estrelas em {snapshot['updated_at']}.")
    return True


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Atualiza o snapshot público de estrelas do GitHub.")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT, help="arquivo JSON de saída")
    parser.add_argument("--api-url", default=API_URL, help="endpoint da API do GitHub")
    parser.add_argument("--check", action="store_true", help="valida o snapshot atual sem acessar a rede")
    args = parser.parse_args(argv)

    try:
        if args.check:
            current = load_snapshot(args.output)
            if current is None:
                raise SnapshotError(f"snapshot ausente ou ilegível: {args.output}")
            validate_snapshot(current)
            print(f"Snapshot válido: {current['stars']} estrelas em {current['updated_at']}.")
            return 0
        token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
        refresh(args.output, args.api_url, token)
    except SnapshotError as error:
        print(f"erro: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
