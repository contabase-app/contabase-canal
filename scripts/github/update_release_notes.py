#!/usr/bin/env python3
"""Refresh the public release-notes snapshot used by the setup center.

The website never calls the GitHub API. The browser reads a same-origin
snapshot, and this script (run by the "Release notes snapshot" workflow) is
the only part that talks to GitHub.

Each channel has its own snapshot. Today `/setup` is dedicated to Beta, so the
workflow publishes public/channels/beta-notes.json. When Stable is released,
run the same script with `--channel stable` and point the new Stable page to
public/channels/stable-notes.json; the Beta page keeps its own snapshot.

Usage:
    python3 scripts/github/update_release_notes.py                  # Beta snapshot
    python3 scripts/github/update_release_notes.py --channel beta
    python3 scripts/github/update_release_notes.py --check
    GITHUB_TOKEN=... python3 scripts/github/update_release_notes.py
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

REPOSITORY = "contabase-app/contabase"
API_BASE = "https://api.github.com/repos/" + REPOSITORY + "/releases/tags/"
SCHEMA_VERSION = 1
DEFAULT_CHANNEL = "beta"
ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CHANNELS = ROOT / "public" / "channels"
USER_AGENT = "contabase-canal-release-notes/1"
CHANNELS = {
    "beta": {"manifest": "beta.json", "tag": re.compile(r"^v\d+\.\d+\.\d+-beta\.\d+$")},
    "stable": {"manifest": "stable.json", "tag": re.compile(r"^v\d+\.\d+\.\d+$")},
}
LABEL = re.compile(r"^([A-Za-zÀ-ÿ0-9][^:]{1,38}):\s*(.+)$")


class NotesError(RuntimeError):
    """Raised when the release payload or the local snapshot is not valid."""


def utc_timestamp(now: datetime | None = None) -> str:
    moment = now or datetime.now(timezone.utc)
    return moment.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def strip_inline_markdown(text: str) -> str:
    text = re.sub(r"!\[([^\]]*)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"`([^`]*)`", r"\1", text)
    text = re.sub(r"\*\*([^*]+)\*\*", r"\1", text)
    text = re.sub(r"\*([^*]+)\*", r"\1", text)
    text = re.sub(r"<[^>]+>", "", text)
    text = re.sub(r"\s*\u2014\s*", ", ", text)
    text = re.sub(r"\s+", " ", text).strip()
    text = re.sub(r"^,\s*", "", text)
    text = re.sub(r",\s*$", "", text)
    return re.sub(r",\s*,", ", ", text)


def parse_release_body(body: str) -> tuple[str, list[dict[str, str]]]:
    paragraphs: list[str] = []
    current: list[str] = []
    for raw in body.replace("\r\n", "\n").split("\n"):
        line = raw.strip()
        if not line:
            if current:
                paragraphs.append(" ".join(current))
                current = []
            continue
        if line.startswith("- "):
            line = line[2:].strip()
        current.append(line)
    if current:
        paragraphs.append(" ".join(current))

    paragraphs = [
        paragraph for paragraph in paragraphs
        if not (re.match(r"^(veja|leia|consulte)\b", paragraph, re.IGNORECASE) and "](" in paragraph)
    ]

    cleaned = [strip_inline_markdown(paragraph) for paragraph in paragraphs]
    cleaned = [paragraph for paragraph in cleaned if paragraph]
    if not cleaned:
        return "", []

    headline = cleaned[0]
    items: list[dict[str, str]] = []
    for paragraph in cleaned[1:]:
        match = LABEL.match(paragraph)
        if match:
            items.append({"label": match.group(1).strip(), "text": match.group(2).strip()})
        else:
            items.append({"label": "", "text": paragraph})
    return headline, items


def read_manifest(path: Path) -> dict[str, Any]:
    try:
        with path.open("r", encoding="utf-8") as handle:
            manifest = json.load(handle)
    except (OSError, ValueError) as error:
        raise NotesError(f"manifesto ilegível: {path}") from error
    if not isinstance(manifest, dict):
        raise NotesError(f"manifesto inválido: {path}")
    return manifest


def select_channel(channels_dir: Path, channel: str = DEFAULT_CHANNEL) -> str:
    if channel not in CHANNELS:
        raise NotesError(f"canal não suportado: {channel}")
    manifest = read_manifest(channels_dir / CHANNELS[channel]["manifest"])
    version = manifest.get("version")
    if not isinstance(version, str) or not CHANNELS[channel]["tag"].match(version):
        raise NotesError(f"canal {channel} não tem versão publicada válida")
    return version


def snapshot_path(channels_dir: Path, channel: str) -> Path:
    return channels_dir / (channel + "-notes.json")


def build_snapshot(release: Any, channel: str, tag: str) -> dict[str, Any]:
    if not isinstance(release, dict):
        raise NotesError("resposta da API deve ser um objeto JSON")
    if release.get("tag_name") != tag:
        raise NotesError("tag da release não corresponde ao manifesto")
    body = release.get("body")
    if not isinstance(body, str) or not body.strip():
        raise NotesError("release sem notas publicadas")
    headline, items = parse_release_body(body)
    if not headline:
        raise NotesError("não foi possível extrair as notas da release")
    html_url = release.get("html_url")
    if not isinstance(html_url, str) or not html_url.startswith("https://github.com/"):
        raise NotesError("html_url inválido na release")
    published_at = release.get("published_at")
    if not isinstance(published_at, str) or not published_at:
        raise NotesError("published_at ausente na release")
    title = release.get("name")
    if not isinstance(title, str) or not title.strip():
        title = tag
    return {
        "schema_version": SCHEMA_VERSION,
        "channel": channel,
        "version": tag,
        "title": title.strip(),
        "headline": headline,
        "published_at": published_at,
        "html_url": html_url,
        "items": items,
        "updated_at": utc_timestamp(),
    }


def validate_snapshot(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise NotesError("snapshot deve ser um objeto JSON")
    if value.get("schema_version") != SCHEMA_VERSION:
        raise NotesError("schema_version inválido")
    channel = value.get("channel")
    if channel not in CHANNELS:
        raise NotesError("channel inválido no snapshot")
    version = value.get("version")
    if not isinstance(version, str) or not CHANNELS[channel]["tag"].match(version):
        raise NotesError("version inválida no snapshot")
    for field in ("title", "headline", "published_at", "updated_at"):
        if not isinstance(value.get(field), str) or not value[field].strip():
            raise NotesError(f"{field} inválido no snapshot")
    html_url = value.get("html_url")
    if not isinstance(html_url, str) or not html_url.startswith("https://github.com/"):
        raise NotesError("html_url inválido no snapshot")
    items = value.get("items")
    if not isinstance(items, list):
        raise NotesError("items inválido no snapshot")
    for item in items:
        if not isinstance(item, dict) or not isinstance(item.get("label"), str) or not isinstance(item.get("text"), str):
            raise NotesError("item inválido no snapshot")
    return value


def load_snapshot(path: Path) -> dict[str, Any] | None:
    try:
        with path.open("r", encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return None


def write_snapshot(path: Path, snapshot: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(snapshot, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(temporary, path)


def fetch_release(tag: str, token: str | None = None, timeout: float = 30.0) -> dict[str, Any]:
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": USER_AGENT,
    }
    if token:
        headers["Authorization"] = "Bearer " + token
    request = urllib.request.Request(API_BASE + tag, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        raise NotesError(f"GitHub respondeu HTTP {error.code} para {tag}") from error
    except urllib.error.URLError as error:
        raise NotesError(f"falha ao consultar o GitHub: {error.reason}") from error
    except ValueError as error:
        raise NotesError("resposta da API não é JSON válido") from error
    return payload


def refresh(
    output: Path,
    channels_dir: Path,
    channel: str = DEFAULT_CHANNEL,
    token: str | None = None,
    fetch=fetch_release,
) -> bool:
    tag = select_channel(channels_dir, channel)
    snapshot = build_snapshot(fetch(tag, token), channel, tag)
    existing = load_snapshot(output)
    if existing is not None:
        try:
            validate_snapshot(existing)
        except NotesError:
            existing = None
    if existing is not None:
        current = {key: existing.get(key) for key in ("channel", "version", "title", "headline", "published_at", "html_url", "items")}
        fresh = {key: snapshot[key] for key in current}
        if current == fresh:
            print(f"Sem alterações: notas de {tag}.")
            return False
    write_snapshot(output, snapshot)
    print(f"Snapshot atualizado: notas de {tag}.")
    return True


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Atualiza o snapshot público das notas da release publicada.")
    parser.add_argument("--channel", choices=sorted(CHANNELS), default=DEFAULT_CHANNEL,
                        help="canal cujo manifesto define a tag (padrão: beta)")
    parser.add_argument("--output", type=Path, default=None,
                        help="arquivo JSON de saída (padrão: public/channels/<canal>-notes.json)")
    parser.add_argument("--channels", type=Path, default=DEFAULT_CHANNELS, help="diretório dos manifestos de canal")
    parser.add_argument("--check", action="store_true", help="valida o snapshot atual sem acessar a rede")
    args = parser.parse_args(argv)

    output = args.output or snapshot_path(args.channels, args.channel)

    try:
        if args.check:
            current = load_snapshot(output)
            if current is None:
                raise NotesError(f"snapshot ausente ou ilegível: {output}")
            validate_snapshot(current)
            if current.get("channel") != args.channel:
                raise NotesError(f"snapshot não pertence ao canal {args.channel}")
            print(f"Snapshot válido: notas de {current['version']}.")
            return 0
        token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
        refresh(output, args.channels, args.channel, token)
    except NotesError as error:
        print(f"erro: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
