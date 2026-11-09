"""Bounded public downloads and exact-tag preparation. No installer execution."""

from dataclasses import dataclass
import hashlib
import io
import os
from pathlib import Path, PurePosixPath
import re
import subprocess
import tarfile
import time
from typing import Optional
import urllib.error
import urllib.parse
import urllib.request

import contract as c

SITE = 'https://get-contabase.pages.dev'
API = 'https://api.github.com/repos/contabase-app/contabase'
REPO = 'https://github.com/contabase-app/contabase.git'
RAW = 'https://raw.githubusercontent.com/contabase-app/contabase'
REGISTRY = 'https://ghcr.io/v2/contabase-app/contabase/manifests/'
IMAGE_REPOSITORY = 'ghcr.io/contabase-app/contabase'
OCI_INDEX_TYPES = ('application/vnd.oci.image.index.v1+json',
                   'application/vnd.docker.distribution.manifest.list.v2+json')


class Missing(Exception):
    pass


@dataclass(frozen=True)
class Prepared:
    root: Path
    identity: Optional[dict]
    archive: Optional[Path] = None


def allowed(url):
    p = urllib.parse.urlsplit(url)
    c.require(p.scheme == 'https' and not p.username and not p.password
              and p.port in (None, 443) and not p.fragment, 'origem HTTPS não permitida')
    routes = {
        'get-contabase.pages.dev': r'/channels/(?:beta|stable|releases-v1)\.json',
        'api.github.com': r'/repos/contabase-app/contabase/(?:commits/[^/]+|releases/tags/[^/]+|tarball/[0-9a-f]{40})',
        'raw.githubusercontent.com': r'/contabase-app/contabase/[0-9a-f]{40}/scripts/(?:install-contabase-release\.sh|lib/contabase-bootstrap-adapter\.sh|lib/contabase-update-wrapper\.sh)',
        'github.com': r'/contabase-app/contabase/releases/download/[^/]+/(?:checksums\.txt|contabase-linux-(?:amd64|arm64)\.tar\.gz)',
        'codeload.github.com': r'/contabase-app/contabase/(?:legacy\.tar\.gz|tar\.gz)/[0-9a-f]{40}',
        'release-assets.githubusercontent.com': r'/[^\s]+',
        'ghcr.io': r'/(?:token|v2/contabase-app/contabase/manifests/[^/]+)',
    }
    c.require(p.hostname in routes and re.fullmatch(routes[p.hostname], p.path),
              'origem ou caminho de download não permitido')
    c.require(not p.query or p.hostname in ('release-assets.githubusercontent.com', 'ghcr.io'),
              'query não permitida')


class Redirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        allowed(newurl)
        old = urllib.parse.urlsplit(req.full_url)
        new = urllib.parse.urlsplit(newurl)
        permitted = ((old.hostname == 'api.github.com' and '/tarball/' in old.path
                      and new.hostname == 'codeload.github.com')
                     or (old.hostname == 'github.com' and '/releases/download/' in old.path
                         and new.hostname == 'release-assets.githubusercontent.com'))
        c.require(permitted, 'redirecionamento não permitido')
        # Never forward headers (including registry credentials) across origins.
        return urllib.request.Request(newurl, headers={'User-Agent': 'ContaBase-Bootstrap/1'})


class Network:
    def __init__(self):
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), Redirects())

    def fetch(self, url, destination=None, limit=1048576, headers=None):
        allowed(url)
        request = urllib.request.Request(url, headers=dict(
            {'User-Agent': 'ContaBase-Bootstrap/1', 'Accept': 'application/vnd.github+json'},
            **(headers or {})))
        try:
            with self.opener.open(request, timeout=15) as response:
                allowed(response.url)
                c.require(response.status == 200, 'resposta de download inválida')
                length = response.headers.get('Content-Length')
                c.require(length is None or int(length) <= limit, 'download excede limite')
                output = destination.open('xb') if destination else io.BytesIO()
                with output:
                    start, size = time.monotonic(), 0
                    while True:
                        block = response.read(min(65536, limit + 1 - size))
                        if not block:
                            break
                        size += len(block)
                        c.require(size <= limit and time.monotonic() - start < 180,
                                  'limite de download/tempo excedido')
                        output.write(block)
                    return None if destination else output.getvalue()
        except urllib.error.HTTPError as error:
            if error.code == 404:
                raise Missing() from None
            raise c.Rejected('download indisponível; nenhuma versão alternativa foi escolhida') from None
        except (OSError, ValueError, urllib.error.URLError):
            raise c.Rejected('falha de rede ou timeout; tente novamente explicitamente') from None

    def document(self, url):
        result = c.load(self.fetch(url).decode('utf-8'))
        c.require(isinstance(result, dict), 'documento remoto deve ser objeto JSON')
        return result


def sha(path):
    result = hashlib.sha256()
    with path.open('rb') as source:
        for block in iter(lambda: source.read(65536), b''):
            result.update(block)
    return result.hexdigest()


def checked_download(net, url, path, digest):
    net.fetch(url, path, limit=536870912)
    c.require(sha(path) == digest, 'SHA-256 do payload divergente')


def release_identity(net, manifest, chosen):
    version = chosen['version']
    release = net.document(API + '/releases/tags/' + version)
    c.require(release.get('tag_name') == version and release.get('draft') is False
              and release.get('prerelease') is (manifest['channel'] == 'beta')
              and release.get('published_at') == chosen['published_at'],
              'release não publicada ou identidade/tipo/data divergente')
    commit = net.document(API + '/commits/' + version)
    c.require(commit.get('sha') == chosen['commit'], 'tag movida ou commit divergente')
    return release


def verify_docker(net, chosen, arch):
    token = net.document('https://ghcr.io/token?service=ghcr.io&scope=repository:contabase-app/contabase:pull')
    credential = token.get('token')
    c.require(isinstance(credential, str) and 0 < len(credential) < 16384
              and '\n' not in credential and '\r' not in credential, 'token GHCR inválido')
    headers = {'Authorization': 'Bearer ' + credential,
               'Accept': 'application/vnd.oci.image.index.v1+json, application/vnd.docker.distribution.manifest.list.v2+json, application/vnd.oci.image.manifest.v1+json, application/vnd.docker.distribution.manifest.v2+json'}
    proof = chosen['methods']['docker'][arch]
    index = net.fetch(REGISTRY + chosen['version'], headers=headers)
    index_digest = 'sha256:' + hashlib.sha256(index).hexdigest()
    c.require(index_digest == 'sha256:' + proof['index_sha256'], 'índice GHCR divergente')
    document = c.load(index.decode())
    c.require(isinstance(document, dict) and document.get('schemaVersion') == 2
              and document.get('mediaType') in OCI_INDEX_TYPES
              and isinstance(document.get('manifests'), list), 'índice OCI inválido')
    records = document['manifests']
    c.require(0 < len(records) <= 64
              and all(isinstance(r, dict) and isinstance(r.get('platform'), dict) for r in records),
              'plataformas OCI inválidas')
    matches = [r for r in records if r.get('platform', {}).get('os') == 'linux'
               and r.get('platform', {}).get('architecture') == arch]
    c.require(len(matches) == 1, 'plataforma ou digest GHCR divergente')
    platform_digest = matches[0].get('digest')
    c.require(isinstance(platform_digest, str) and re.fullmatch(r'sha256:[0-9a-f]{64}', platform_digest),
              'digest da plataforma GHCR inválido')
    c.require(platform_digest == 'sha256:' + proof['payload_sha256'], 'plataforma ou digest GHCR divergente')
    payload = net.fetch(REGISTRY + platform_digest, headers=headers)
    c.require(hashlib.sha256(payload).hexdigest() == proof['payload_sha256'], 'manifest GHCR divergente')
    return {'version': chosen['version'], 'channel': chosen['channel'],
            'index_digest': index_digest, 'platform': 'linux/' + arch,
            'platform_digest': platform_digest}


def run_git(arguments, root):
    environment = {'PATH': os.defpath, 'HOME': str(root), 'LANG': 'C',
                   'GIT_CONFIG_NOSYSTEM': '1', 'GIT_CONFIG_GLOBAL': os.devnull,
                   'GIT_TERMINAL_PROMPT': '0'}
    command = ['git', '-c', 'core.hooksPath=' + os.devnull,
               '-c', 'http.followRedirects=false', '-c', 'credential.helper=',
               '-c', 'protocol.allow=never', '-c', 'protocol.https.allow=always'] + arguments
    try:
        result = subprocess.run(command, cwd=root, env=environment, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, timeout=180, check=True)
    except (OSError, subprocess.SubprocessError):
        raise c.Rejected('preparação Git da tag exata falhou; sem fallback de branch') from None
    return result.stdout


def checkout(chosen, root, git=run_git):
    repository = root / 'checkout'
    repository.mkdir(mode=0o700)
    git(['init', '-q', str(repository)], root)
    git(['-C', str(repository), 'remote', 'add', 'origin', REPO], root)
    git(['-C', str(repository), 'fetch', '--depth=1', '--no-tags', 'origin',
         'refs/tags/' + chosen['version']], root)
    actual = git(['-C', str(repository), 'rev-parse', 'FETCH_HEAD^{commit}'], root).decode().strip()
    c.require(actual == chosen['commit'], 'commit do checkout divergente')
    tree = git(['-C', str(repository), 'ls-tree', '-r', actual], root).decode()
    c.require(all(line.startswith(('100644 ', '100755 ')) for line in tree.splitlines()),
              'checkout com symlink/submódulo não suportado')
    git(['-C', str(repository), 'checkout', '--detach', '-q', actual], root)
    c.require((repository / 'VERSION').read_text().strip() == chosen['version'], 'VERSION do checkout divergente')
    for name in ('docker-compose.yml', 'Dockerfile', '.env.docker.example', 'go.mod', 'package-lock.json',
                 'scripts/install-contabase-docker.sh', 'scripts/install-contabase-source.sh',
                 'scripts/lib', 'templates', 'assets', 'internal', 'cmd'):
        c.require((repository / name).exists(), 'checkout incompleto')
    return repository


def source_archive_matches(archive, repository):
    # Inspect without extracting. Git owns materialization of the complete tree.
    total, count, paths, roots = 0, 0, set(), set()
    start = time.monotonic()
    with tarfile.open(archive, 'r:gz') as bundle:
        for member in bundle:
            count += 1
            c.require(count <= 50000 and time.monotonic() - start < 180, 'archive excede limite de entradas/tempo')
            path = PurePosixPath(member.name)
            c.require(not path.is_absolute() and '..' not in path.parts and path.parts,
                      'archive com caminho inseguro')
            roots.add(path.parts[0])
            c.require(len(roots) == 1 and (member.isfile() or member.isdir()),
                      'archive com link/tipo não permitido')
            if member.isdir():
                continue
            relative = Path(*path.parts[1:])
            c.require(relative.parts and relative not in paths and member.size <= 67108864,
                      'archive inválido ou duplicado')
            paths.add(relative)
            total += member.size
            c.require(total <= 1073741824 and len(paths) <= 50000, 'archive excede limite')
            target = repository / relative
            c.require(target.is_file() and not target.is_symlink(), 'archive fora do checkout')
            stream = bundle.extractfile(member)
            c.require(hashlib.sha256(stream.read()).hexdigest() == sha(target), 'source não corresponde à tag')
    c.require(Path('VERSION') in paths and Path('go.mod') in paths
              and Path('scripts/install-contabase-source.sh') in paths, 'source incompleto')


def prepare(net, manifest, chosen, method, arch, root, git=run_git):
    release = release_identity(net, manifest, chosen)
    proof = chosen['methods'][method][arch]
    if method == 'docker':
        identity = verify_docker(net, chosen, arch)
        repository = checkout(chosen, root, git)
        return Prepared(repository, identity)
    if method == 'source':
        archive = root / 'source.tar.gz'
        checked_download(net, API + '/tarball/' + chosen['commit'], archive, proof['payload_sha256'])
        repository = checkout(chosen, root, git)
        source_archive_matches(archive, repository)
        identity = {'version': chosen['version'], 'channel': chosen['channel'],
                    'commit': chosen['commit'], 'payload_sha256': proof['payload_sha256'],
                    'archive': 'github-tarball'}
        return Prepared(repository, identity, archive)
    asset = 'contabase-linux-' + arch + '.tar.gz'
    base = 'https://github.com/contabase-app/contabase/releases/download/' + chosen['version'] + '/'
    for name in ('checksums.txt', asset):
        matches = [a for a in release.get('assets', []) if a.get('name') == name]
        c.require(len(matches) == 1 and matches[0].get('browser_download_url') == base + name,
                  'asset oficial ausente/duplicado ou origem divergente')
    checksums = root / 'checksums.txt'
    net.fetch(base + 'checksums.txt', checksums)
    c.require(sha(checksums) == proof['checksums_sha256'], 'checksums divergente')
    lines = [re.fullmatch(r'([a-f0-9]{64}) [ *]([^/\s]+)', line)
             for line in checksums.read_text().splitlines()]
    c.require(lines and all(lines), 'formato de checksums inválido')
    matches = [line.group(1) for line in lines if line.group(2) == asset]
    c.require(matches == [proof['payload_sha256']], 'checksum do asset ausente/duplicado/divergente')
    checked_download(net, base + asset, root / asset, proof['payload_sha256'])
    # Keep the Release helper and adapter library intact, addressed by the verified public commit.
    lib = root / 'lib'
    lib.mkdir(mode=0o700)
    helper = root / 'install-contabase-release.sh'
    net.fetch(RAW + '/' + chosen['commit'] + '/scripts/install-contabase-release.sh', helper)
    c.require(helper.stat().st_size > 0, 'helper Release vazio')
    for name in ('contabase-bootstrap-adapter.sh', 'contabase-update-wrapper.sh'):
        target = lib / name
        net.fetch(RAW + '/' + chosen['commit'] + '/scripts/lib/' + name, target)
        c.require(target.stat().st_size > 0, 'helper de suporte vazio')
    identity = {'version': chosen['version'], 'channel': chosen['channel'], 'asset': asset,
                'platform': 'linux/' + arch, 'payload_sha256': proof['payload_sha256'],
                'checksums_sha256': proof['checksums_sha256']}
    return Prepared(root, identity)

