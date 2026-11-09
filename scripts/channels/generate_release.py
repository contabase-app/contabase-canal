#!/usr/bin/env python3
"""Generate authenticated updater/channel candidates outside the publishable tree.

Published release:
  python3 scripts/channels/generate_release.py \
    --source-root /path/to/public-tag-checkout \
    --version v1.0.0-beta.8 --commit <40-hex> --published-at <RFC3339-UTC> \
    --evidence evidence.json --catalog-base public/channels/releases-v1.json \
    --manifest-base public/channels/beta.json --output /tmp/candidate

Unpublished Stable:
  python3 scripts/channels/generate_release.py --unpublished \
    --manifest-base public/channels/stable.json --output /tmp/stable

The evidence file contains only {"state": "published|homologated", "methods": {...}}.
Hashes are computed from the source tree; evidence is never invented.
"""

import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'public/bootstrap'))
import contract as c

RELEASE_URL = 'https://github.com/contabase-app/contabase/releases/tag/'
DEFAULT_STABLE_MESSAGE = ('Nenhuma release stable publicada ainda. '
                          'Use /beta/install.sh ou fixe CONTABASE_VERSION.')
# Keep this list identical to the F3-C authenticated bundle allowlist.
BUNDLE_PATHS = (
    'VERSION',
    'scripts/lib/contabase-docker-image-update.py',
    'scripts/lib/contabase-install-state.sh',
    'scripts/lib/contabase-recovery.sh',
    'scripts/lib/contabase-update-wrapper.sh',
    'scripts/update-contabase-docker.sh',
    'scripts/update-contabase-release.sh',
    'scripts/update-contabase-source.sh',
)


def sha256(raw):
    return hashlib.sha256(raw).hexdigest()


def canonical(data):
    return (json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + '\n').encode('utf-8')


def read_json(path):
    return c.load(Path(path).read_text(encoding='utf-8'))


def bundle_paths(source):
    source = Path(source)
    c.require(source.is_dir() and not source.is_symlink(), 'source root invalida')
    for relative in BUNDLE_PATHS:
        current = source
        for part in Path(relative).parts:
            current = current / part
            c.require(not current.is_symlink(), 'symlink no bundle: ' + relative)
        c.require(current.is_file(), 'arquivo ausente no bundle: ' + relative)
    return source


def git(source, *arguments):
    environment = {'PATH': os.defpath, 'LANG': 'C', 'GIT_CONFIG_NOSYSTEM': '1',
                   'GIT_CONFIG_GLOBAL': os.devnull, 'GIT_TERMINAL_PROMPT': '0'}
    try:
        return subprocess.run(['git', '-C', str(source), *arguments], env=environment,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60)
    except (OSError, subprocess.SubprocessError):
        raise c.Rejected('git indisponivel para verificar o commit') from None


def verify_source(source, version, commit):
    source = bundle_paths(source)
    c.digest(commit, 40)
    c.require((source / 'VERSION').read_text(encoding='ascii').strip() == version,
              'VERSION da origem diverge da versao alvo')
    if (source / '.git').exists() or (source / '.git').is_symlink():
        current = git(source, 'rev-parse', 'HEAD')
        c.require(current.returncode == 0 and current.stdout.decode().strip() == commit,
                  'commit da origem diverge do informado')
        for relative in BUNDLE_PATHS:
            changed = git(source, 'status', '--porcelain', '--untracked-files=all', '--', relative)
            c.require(changed.returncode == 0 and not changed.stdout.strip(),
                      'bundle difere do commit: ' + relative)
    return source


def updater_manifest(source, commit):
    lines = ['commit=' + commit]
    for relative in BUNDLE_PATHS:
        lines.append(sha256((source / relative).read_bytes()) + '  ' + relative)
    raw = ('\n'.join(lines) + '\n').encode('ascii')
    c.require(b'\r' not in raw, 'CRLF nao permitido no updater.sha256')
    return raw


def evidence(path):
    data = read_json(path)
    c.require(isinstance(data, dict) and set(data) == {'state', 'methods'}, 'campos da evidencia')
    c.require(data['state'] in ('published', 'homologated'), 'estado da evidencia')
    return data


def base_manifest(path, channel):
    if not path:
        return None
    data = read_json(path)
    c.manifest(data)
    c.require(data['channel'] == channel and data['release_type'] == channel,
              'manifesto base pertence a outro canal')
    return data


def published_manifest(version, channel, published_at, commit, updater_sha, base, args):
    data = {'schema_version': 1, 'channel': channel, 'release_type': channel,
            'version': version, 'published_at': published_at,
            'display_name': args.display_name or (base or {}).get('display_name') or channel.capitalize(),
            'next_display_name': args.next_display_name,
            'notes_url': args.notes_url or RELEASE_URL + version,
            'commit': commit, 'updater_manifest_sha256': updater_sha}
    return c.manifest(data)


def unpublished_manifest(channel, base, args):
    c.require(channel == 'stable', 'somente Stable pode estar sem versao publicada')
    data = {'schema_version': 1, 'channel': channel, 'release_type': channel,
            'version': None, 'published_at': None,
            'display_name': args.display_name or (base or {}).get('display_name') or 'Stable',
            'next_display_name': args.next_display_name,
            'message': (base or {}).get('message') or DEFAULT_STABLE_MESSAGE}
    return c.manifest(data)


def merged_catalog(path, entry):
    base = None
    if path:
        base = read_json(path)
        c.catalog(base)
    releases = [] if base is None else list(base['releases'])
    for old in releases:
        if old['version'] == entry['version']:
            c.require(old['commit'] == entry['commit'],
                      'versao ja materializada com outro commit')
            c.require(old.get('updater_manifest_sha256', entry['updater_manifest_sha256']) ==
                      entry['updater_manifest_sha256'],
                      'versao ja materializada com outro updater.sha256')
    releases = [item for item in releases if item['version'] != entry['version']]
    releases.append(entry)
    releases.sort(key=lambda item: c.version(item['version']), reverse=True)
    data = {'schema_version': 1, 'releases': releases}
    return c.catalog(data)


def output_directory(value, source=None):
    requested = Path(value)
    c.require(not requested.is_symlink(), 'diretorio de saida e symlink')
    output = requested.resolve()
    public = (ROOT / 'public').resolve()
    c.require(output != public and public not in output.parents,
              'saida deve ficar fora de public/')
    if source is not None:
        source = Path(source).resolve()
        c.require(output != source and source not in output.parents,
                  'saida deve ficar fora da origem versionada')
    c.require(not output.is_symlink(), 'diretorio de saida e symlink')
    output.mkdir(parents=True, exist_ok=True)
    c.require(output.is_dir(), 'diretorio de saida invalido')
    return output


def write(path, raw):
    c.require(not path.is_symlink(), 'destino de saida e symlink')
    path.write_bytes(raw)
    path.chmod(0o644)


def generate(args):
    if args.unpublished:
        c.require(not any((args.source_root, args.version, args.commit, args.published_at,
                           args.evidence, args.catalog_base)),
                  'modo sem versao nao aceita identidade publicada')
        channel = args.channel or 'stable'
        base = base_manifest(args.manifest_base, channel)
        output = output_directory(args.output)
        manifest = unpublished_manifest(channel, base, args)
        raw = canonical(manifest)
        c.require(len(raw) <= 65536, 'manifesto excede o limite do dispatcher')
        write(output / (channel + '.json'), raw)
        return {'channel': channel, 'version': None, 'files': [channel + '.json']}

    for name in ('source_root', 'version', 'commit', 'published_at', 'evidence'):
        c.require(getattr(args, name), 'parametro obrigatorio ausente: ' + name)
    version = args.version
    channel = c.channel_for(version)
    c.require(args.channel in (None, channel), 'versao fora do canal informado')
    source = verify_source(args.source_root, version, args.commit)
    proof = evidence(args.evidence)
    raw = updater_manifest(source, args.commit)
    updater_sha = sha256(raw)
    entry = {'version': version, 'channel': channel, 'commit': args.commit,
             'published_at': args.published_at, 'state': proof['state'],
             'methods': proof['methods'], 'updater_manifest_sha256': updater_sha}
    base = base_manifest(args.manifest_base, channel)
    manifest = published_manifest(version, channel, args.published_at, args.commit,
                                  updater_sha, base, args)
    catalog = merged_catalog(args.catalog_base, entry)
    if entry['state'] == 'homologated':
        method = next(iter(entry['methods']))
        arch = next(iter(entry['methods'][method]))
        c.available(manifest, catalog, method, arch)
    catalog_raw = canonical(catalog)
    manifest_raw = canonical(manifest)
    c.require(len(raw) <= 65536, 'updater.sha256 excede o limite do dispatcher')
    c.require(len(catalog_raw) <= 1048576, 'catalogo excede o limite do dispatcher')
    c.require(len(manifest_raw) <= 65536, 'manifesto excede o limite do dispatcher')
    output = output_directory(args.output, source)
    write(output / 'updater.sha256', raw)
    write(output / 'releases-v1.json', catalog_raw)
    write(output / (channel + '.json'), manifest_raw)
    return {'channel': channel, 'version': version, 'commit': args.commit,
            'updater_manifest_sha256': updater_sha,
            'files': ['updater.sha256', 'releases-v1.json', channel + '.json']}


def arguments(argv):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source-root')
    parser.add_argument('--version')
    parser.add_argument('--commit')
    parser.add_argument('--published-at')
    parser.add_argument('--evidence')
    parser.add_argument('--output', required=True)
    parser.add_argument('--catalog-base')
    parser.add_argument('--manifest-base')
    parser.add_argument('--channel', choices=('beta', 'stable'))
    parser.add_argument('--unpublished', action='store_true',
                        help='gera stable.json com version=null')
    parser.add_argument('--display-name')
    parser.add_argument('--next-display-name')
    parser.add_argument('--notes-url')
    return parser.parse_args(argv)


def main(argv=None):
    try:
        result = generate(arguments(argv))
    except (c.Rejected, OSError, ValueError, UnicodeError, KeyError, TypeError) as error:
        print('Erro: ' + str(error), file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == '__main__':
    sys.exit(main())
