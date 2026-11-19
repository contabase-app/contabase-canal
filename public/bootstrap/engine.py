#!/usr/bin/env python3
"""Installation wizard: exact admission, verified payloads and per-method dispatch."""

import argparse
import copy
from dataclasses import dataclass
import errno
import hashlib
import ipaddress
import os
from pathlib import Path
import platform
import re
import shutil
import signal
import socket
import subprocess
import sys
import tarfile
import tempfile
import urllib.parse

sys.dont_write_bytecode = True
import contract as c
import transport as t

SAFE_PATH = '/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin:/snap/bin'


class Cancelled(Exception):
    pass


class Console:
    def __init__(self, stream=None):
        self.stream = stream

    def ask(self, label):
        c.require(self.stream is not None, 'sem TTY: use modo não interativo com parâmetros completos e --yes')
        print(label, end=' ', flush=True)
        value = self.stream.readline()
        if not value:
            raise Cancelled()
        value = value.strip()
        if value.lower() in ('cancelar', 'sair'):
            raise Cancelled()
        return value


def arguments(argv):
    p = argparse.ArgumentParser(description='ContaBase: assistente de instalação. Não instala dependências automaticamente.')
    p.add_argument('--entry-channel', choices=('beta', 'stable'), help=argparse.SUPPRESS)
    p.add_argument('--channel', choices=('beta', 'stable'))
    p.add_argument('--version')
    p.add_argument('--method', choices=('docker', 'release', 'source'))
    p.add_argument('--profile', choices=('local', 'lan', 'proxy', 'tunnel', 'advanced'))
    p.add_argument('--port', type=int)
    p.add_argument('--lan-ip')
    p.add_argument('--base-url')
    p.add_argument('--allowed-hosts')
    p.add_argument('--trusted-proxies')
    p.add_argument('--install-dir')
    p.add_argument('--data-dir')
    p.add_argument('--config-dir')
    p.add_argument('--non-interactive', action='store_true')
    p.add_argument('--yes', action='store_true', help='autorização explícita; exige todos os parâmetros no modo não interativo')
    mode = p.add_mutually_exclusive_group()
    mode.add_argument('--plan', action='store_true', help='somente resumo; não baixa payloads nem instala')
    mode.add_argument('--prepare-only', action='store_true', help='valida payloads em temporário; remove ao encerrar e não instala')
    return p.parse_args(argv)


def resolve_inputs(args, environ):
    for key, expected in (('CONTABASE_CHANNEL_BASE', t.SITE), ('CONTABASE_RAW_BASE', t.RAW),
                          ('CONTABASE_REPO', t.REPO.removesuffix('.git'))):
        c.require(key not in environ or environ[key] == expected, 'origem alternativa não permitida')
    c.require(environ.get('CONTABASE_ALLOW_INSECURE_CHANNEL', '0') == '0', 'HTTP inseguro não permitido')
    for name, variable in (('channel', 'CONTABASE_CHANNEL'), ('version', 'CONTABASE_VERSION'),
                           ('method', 'CONTABASE_INSTALL_METHOD')):
        configured = environ.get(variable)
        supplied = getattr(args, name)
        c.require(not (configured and supplied and configured != supplied), 'parâmetros de seleção conflitantes')
        setattr(args, name, supplied or configured)
    args.channel = args.channel or args.entry_channel or 'stable'
    c.require(args.channel in ('beta', 'stable') and (not args.entry_channel or args.channel == args.entry_channel),
              'canal incompatível com a entrada; escolha /beta/install.sh para Beta ou /install.sh para Stable')
    c.require(args.method is None or args.method in ('docker', 'release', 'source'), 'método inválido')
    if args.version:
        c.require(c.channel_for(args.version) == args.channel, 'versão incompatível com o canal; escolha a entrada correta')
    if args.non_interactive:
        required = ('version', 'method', 'profile', 'port', 'install_dir', 'data_dir', 'config_dir')
        c.require(args.yes and all(getattr(args, name) is not None for name in required),
                  'modo não interativo exige --yes, versão, método, perfil, porta e três diretórios explícitos')
    else:
        c.require(not args.yes, '--yes exige --non-interactive e parâmetros completos')


def manifests(net, channel):
    manifest = c.manifest(net.document(t.SITE + '/channels/' + channel + '.json'))
    c.require(manifest['channel'] == channel, 'manifest pertence a outro canal')
    c.require(manifest['version'] is not None,
              'O canal Stable ainda não possui release publicada. Para Beta, use /beta/install.sh explicitamente.')
    try:
        catalog = c.catalog(net.document(t.SITE + '/channels/releases-v1.json'))
    except t.Missing:
        catalog = None
    return copy.deepcopy((manifest, catalog))


def select_version(args, manifest, catalog, console):
    recommended = manifest['version']
    if catalog is None:
        print('Histórico de versões ainda não disponível. A recomendação pode ser selecionada; instalação depende das provas do catálogo.')
    while not args.version:
        print('Qual versão deseja instalar?\n1) Mais recente — ' + recommended + ' (recomendada)\n2) Selecionar outra versão publicada\n3) Cancelar')
        answer = console.ask('Opção [1]:') or '1'
        if answer == '3':
            raise Cancelled()
        if answer == '2' and catalog is None:
            print('Histórico indisponível; nenhuma lista será inferida de tags.')
            continue
        break
    if args.version:
        selected = args.version
    else:
        if answer == '1':
            selected = recommended
        elif answer == '2':
            entries = sorted((e for e in catalog['releases'] if e['channel'] == args.channel
                              and e['state'] == 'homologated'), key=lambda e: c.version(e['version']), reverse=True)
            # Pages are local slices of the same frozen catalog, never partial tag queries.
            for offset in range(0, len(entries), 20):
                print('\n'.join(e['version'] for e in entries[offset:offset + 20]))
                if offset + 20 < len(entries) and console.ask('Próxima página? [s/N]:').lower() != 's':
                    break
            selected = console.ask('Tag exata homologada (ou cancelar):')
        else:
            raise c.Rejected('opção de versão inválida')
    c.require(c.channel_for(selected) == args.channel, 'versão fora do canal')
    if catalog is None:
        c.require(selected == recommended, 'sem catálogo só a recomendação pode ser selecionada')
    else:
        c.require(any(e['version'] == selected and e['state'] == 'homologated'
                      for e in catalog['releases']), 'versão sem homologação')
    return selected


def method_menu(console):
    print('Como deseja instalar?\n1) Docker — exige admissão por versão e arquitetura.\n2) Binário Linux — bundle Release autenticado com systemd.\n3) Código-fonte — Bootstrap indisponível; Source legado é um fluxo separado.\n4) Voltar.')
    answer = console.ask('Opção:')
    c.require(answer in ('1', '2', '3', '4'), 'opção de método inválida')
    return {'1': 'docker', '2': 'release', '3': 'source', '4': None}[answer]


def private_ipv4(value):
    try:
        address = ipaddress.IPv4Address(value)
        return any(address in ipaddress.ip_network(n) for n in ('10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16'))
    except ValueError:
        return False


def host(value):
    if value in ('localhost', '::1') or private_ipv4(value) or value == '127.0.0.1':
        return value
    # HTTPS public endpoints require a DNS name, never a public HTTP IP.
    c.require(len(value) <= 253 and '.' in value and not re.fullmatch(r'[0-9.]+', value)
              and all(re.fullmatch(r'[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?', s)
                      for s in value.split('.')), 'host/domínio inválido')
    return value.lower()


def proxies(value):
    if not value:
        return ''
    result = []
    for item in value.split(','):
        try:
            network = ipaddress.ip_network(item.strip(), strict=True)
        except ValueError:
            raise c.Rejected('IP/CIDR de proxy inválido') from None
        if network.version == 4:
            permitted = any(network.subnet_of(ipaddress.ip_network(n))
                            for n in ('127.0.0.0/8', '10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16'))
            c.require(permitted and network.prefixlen >= 24, 'proxy deve ser loopback ou rede privada restrita (/24 ou mais específica)')
        else:
            c.require(network == ipaddress.ip_network('::1/128'), 'proxy IPv6 exige ::1 nesta fase')
        result.append(str(network))
    c.require(len(result) <= 16, 'proxies demais')
    return ','.join(result)


@dataclass(frozen=True)
class NetworkConfig:
    profile: str
    port: int
    base_url: str
    allowed_hosts: str
    trusted_proxies: str
    access_mode: str
    bind: str
    internal_port: int


def network_config(args, console, method):
    if not args.profile:
        print('Como você acessará o ContaBase?\n1) Somente nesta máquina (localhost).\n2) Rede local, por IP privado.\n3) Domínio HTTPS com proxy reverso existente.\n4) Cloudflare Tunnel ou proxy equivalente existente.\n5) Configuração avançada.')
        options = {'1': 'local', '2': 'lan', '3': 'proxy', '4': 'tunnel', '5': 'advanced'}
        choice = console.ask('Opção:')
        c.require(choice in options, 'perfil de rede inválido')
        args.profile = options[choice]
    port = args.port if args.port is not None else int(console.ask('Porta do host [8080]:') or '8080')
    c.require(type(port) is int and 1 <= port <= 65535, 'porta inválida')
    profile = args.profile
    trusted = args.trusted_proxies or ''
    if profile == 'local':
        base = 'http://localhost:' + str(port)
        permitted = 'localhost,127.0.0.1,::1'
        mode = 'local-docker' if method == 'docker' else 'local'
        bind = '127.0.0.1'
    elif profile == 'lan':
        ip = args.lan_ip or console.ask('IP privado RFC1918 do servidor:')
        c.require(private_ipv4(ip), 'LAN exige IPv4 privado RFC1918')
        base, permitted, mode, bind = 'http://' + ip + ':' + str(port), ip, 'lan', ip
    else:
        base = args.base_url or console.ask('URL pública HTTPS (avançado também aceita localhost/LAN):')
        parsed = urllib.parse.urlsplit(base)
        c.require(parsed.scheme in ('http', 'https') and not parsed.username and not parsed.password
                  and parsed.path in ('', '/') and not parsed.query and not parsed.fragment, 'APP_BASE_URL inválida')
        domain = host(parsed.hostname or '')
        c.require(parsed.port is None or 1 <= parsed.port <= 65535, 'porta pública inválida')
        permitted = args.allowed_hosts or domain
        if profile == 'advanced' and parsed.scheme == 'http':
            c.require(domain in ('localhost', '127.0.0.1', '::1') or private_ipv4(domain), 'HTTP público inseguro não permitido')
            c.require(parsed.port == port, 'porta HTTP deve ser a porta do host')
            if private_ipv4(domain):
                mode = 'lan'
            else:
                mode = 'local-docker' if method == 'docker' else 'local'
            bind = domain if mode == 'lan' else '127.0.0.1'
        else:
            c.require(parsed.scheme == 'https' and domain not in ('localhost', '::1', '127.0.0.1')
                      and not private_ipv4(domain), 'proxy/tunnel exige domínio HTTPS público')
            mode, bind = 'proxy', '127.0.0.1'
            trusted = args.trusted_proxies if args.trusted_proxies is not None else console.ask('IP/CIDR do proxy existente que conecta diretamente no app:')
            c.require(bool(trusted), 'proxy exige TRUSTED_PROXIES explícito')
    c.require(not args.base_url or args.base_url == base, 'APP_BASE_URL conflita com o perfil')
    if args.allowed_hosts:
        permitted = args.allowed_hosts
    values = [host(s.strip()) for s in permitted.split(',')]
    c.require(len(values) <= 16 and host(urllib.parse.urlsplit(base).hostname) in values,
              'ALLOWED_HOSTS deve conter o host público')
    trusted = proxies(trusted)
    c.require(mode == 'proxy' or not trusted, 'proxy conflita com perfil local/LAN')
    return NetworkConfig(profile, port, base, ','.join(values), trusted, mode, bind,
                         8080 if method == 'docker' else port)


def safe_path(value):
    c.require(isinstance(value, str) and re.fullmatch(r'/[A-Za-z0-9_./-]+', value)
              and '..' not in Path(value).parts and '.' not in value.split('/'), 'diretório absoluto inválido')
    result = Path(value)
    c.require(len(result.parts) >= 3 and str(result) not in ('/usr/bin', '/usr/lib', '/etc/systemd', '/var/lib'),
              'diretório genérico do sistema não permitido')
    for item in (result,) + tuple(result.parents):
        c.require(not item.is_symlink(), 'diretório contém symlink')
    return result


@dataclass(frozen=True)
class Paths:
    install: Path
    data: Path
    config: Path


def paths(args, method, console):
    defaults = ('/opt/contabase', '/opt/contabase/data', '/opt/contabase') if method == 'docker' else (
        '/opt/contabase', '/var/lib/contabase', '/etc/contabase')
    results = []
    for field, default in zip(('install_dir', 'data_dir', 'config_dir'), defaults):
        value = getattr(args, field) or console.ask(field + ' [' + default + ']:') or default
        results.append(safe_path(value))
    if method != 'docker':
        c.require(all(a != b and a not in b.parents and b not in a.parents
                      for i, a in enumerate(results) for b in results[i + 1:]), 'diretórios de bundle/dados/config devem ser separados')
    else:
        c.require(results[1] == results[0] / 'data' and results[2] == results[0],
                  'Docker desta fase preserva data/ e configuração na raiz do checkout')
    return Paths(*results)


class Probe:
    def command(self, command):
        try:
            result = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                    timeout=10, check=True, env={'PATH': SAFE_PATH, 'LANG': 'C'})
            return result.stdout.decode()
        except (OSError, subprocess.SubprocessError, UnicodeError):
            raise c.Rejected('não foi possível verificar serviço/container existente; operação bloqueada') from None

    def existing(self, selected_paths, cwd):
        for path in (selected_paths.install, selected_paths.data, selected_paths.config,
                     Path('/opt/contabase'), Path('/var/lib/contabase'), Path('/etc/contabase')):
            c.require(not path.exists() and not path.is_symlink(),
                      'instalação/diretório existente: use o procedimento de atualização do método correspondente')
        for marker in ('.env', '.env.docker', 'install-state.env', 'contabase.env', 'data',
                       'docker-compose.yml', 'compose.yml', 'compose.yaml'):
            c.require(not (cwd / marker).exists() and not (cwd / marker).is_symlink(),
                      'configuração/Compose/dados existentes no diretório atual: use atualização explícita')
        for directory in ('/etc/systemd/system', '/lib/systemd/system', '/usr/lib/systemd/system'):
            for name in ('contabase.service', 'contabase.service.d'):
                p = Path(directory) / name
                c.require(not p.exists() and not p.is_symlink(), 'serviço ContaBase existente: use atualização explícita')
        if shutil.which('systemctl', path=SAFE_PATH):
            state = self.command(['systemctl', 'show', 'contabase.service', '--property=LoadState', '--value']).strip()
            c.require(state == 'not-found', 'serviço existente ou estado systemd ambíguo')
        if shutil.which('docker', path=SAFE_PATH):
            ids = self.command(['docker', 'ps', '-aq']).split()
            c.require(len(ids) <= 1000 and all(re.fullmatch('[0-9a-f]{12,64}', i) for i in ids), 'inventário Docker ambíguo')
            if ids:
                containers = c.load(self.command(['docker', 'inspect'] + ids))
                for container in containers:
                    name = container.get('Name', '').lower()
                    labels = container.get('Config', {}).get('Labels') or {}
                    c.require('contabase' not in name and all('contabase' not in str(v).lower() for v in labels.values()),
                              'container/Compose ContaBase existente: use atualização explícita')
                    for mount in container.get('Mounts', []):
                        source = Path(mount.get('Source', '/'))
                        c.require(all(source != p and source not in p.parents and p not in source.parents
                                      for p in (selected_paths.install, selected_paths.data, selected_paths.config)),
                                  'container usa diretório selecionado: instalação bloqueada')

    def port(self, port):
        for family, address in ((socket.AF_INET, '0.0.0.0'), (socket.AF_INET6, '::')):
            try:
                with socket.socket(family, socket.SOCK_STREAM) as test:
                    test.bind((address, port))
            except OSError as error:
                if family == socket.AF_INET6 and error.errno in (errno.EAFNOSUPPORT, errno.EADDRNOTAVAIL):
                    continue
                raise c.Rejected('porta indisponível ou sem permissão') from None

    def dependencies(self, method):
        commands = {'docker': ('bash', 'git', 'docker', 'openssl', 'tar', 'python3', 'sqlite3'),
                    'release': ('bash', 'curl', 'tar', 'install', 'openssl', 'systemctl'),
                    'source': ('bash', 'git', 'go', 'node', 'npm', 'curl', 'systemctl', 'sqlite3', 'openssl', 'tar', 'install')}[method]
        missing = [name for name in commands if not shutil.which(name, path=SAFE_PATH)]
        if method in ('source', 'release') and not Path('/run/systemd/system').is_dir():
            missing.append('systemd ativo')
        if method == 'docker' and 'docker' not in missing:
            self.command(['docker', 'compose', 'version'])
        return missing


def target_platform():
    c.require(platform.system() == 'Linux', 'instalação exige Linux')
    arch = {'x86_64': 'amd64', 'amd64': 'amd64', 'aarch64': 'arm64', 'arm64': 'arm64'}.get(platform.machine())
    c.require(arch is not None, 'arquitetura não suportada; use amd64 ou arm64')
    return arch


def selection(manifest, catalog, version, method, arch):
    if catalog is None:
        return None
    # Only the contract chooses. The callback is deliberately not treated as remote verification.
    return c.select(manifest, catalog, method, arch, lambda *_: True, requested=version)


@dataclass(frozen=True)
class Invocation:
    argv: tuple
    cwd: Path
    environment: dict


def digest_file(path):
    result = hashlib.sha256()
    with path.open('rb') as source:
        for block in iter(lambda: source.read(65536), b''):
            result.update(block)
    return result.hexdigest()


def invocation(chosen, method, prepared, network, directories, arch):
    c.require(isinstance(chosen, dict) and chosen.get('state') == 'homologated'
              and arch in chosen.get('methods', {}).get(method, {}), 'sem prova de admissão do método/plataforma')
    c.require(isinstance(prepared, t.Prepared) and prepared.root.is_dir(), 'checkout preparado ausente')
    root = prepared.root
    helper = root / ('install-contabase-release.sh' if method == 'release'
                     else 'scripts/install-contabase-' + method + '.sh')
    c.require(helper.is_file() and not helper.is_symlink(), 'helper do método ausente')
    environment = {'PATH': SAFE_PATH, 'CONTABASE_VERSION': chosen['version'],
                   'CONTABASE_CHANNEL': chosen['channel'], 'CONTABASE_INSTALL_METHOD': method,
                   'CONTABASE_COMMIT': chosen['commit'],
                   'CONTABASE_INSTALL_DIR': str(directories.install),
                   'CONTABASE_CONFIG_DIR': str(directories.config), 'CONTABASE_DATA_DIR': str(directories.data),
                   'CONTABASE_PORT': str(network.port), 'CONTABASE_HOST_BIND': network.bind,
                   'CONTABASE_INTERNAL_PORT': str(network.internal_port), 'APP_BASE_URL': network.base_url,
                   'ALLOWED_HOSTS': network.allowed_hosts, 'TRUSTED_PROXIES': network.trusted_proxies,
                   'CONTABASE_ACCESS_MODE': network.access_mode, 'CONTABASE_FEATURE_INVESTMENTS': 'false',
                   'CONTABASE_INSTALL_DEPS': '0', 'CONTABASE_NETWORK_PROFILE': network.profile,
                   'CONTABASE_INSTALL_MODE': 'initial',
                   'CONTABASE_BOOTSTRAP_ADAPTER': method,
                   'CONTABASE_BOOTSTRAP_CONTRACT_VERSION': '1',
                   'CONTABASE_BOOTSTRAP_CHECKOUT': str(root),
                   'CONTABASE_HELPER_SHA256': digest_file(helper),
                   'CONTABASE_CONFIRM_INSTALL': 'INSTALAR'}
    if method == 'docker':
        identity = prepared.identity
        c.require(isinstance(identity, dict) and set(identity) == {
            'version', 'channel', 'index_digest', 'platform', 'platform_digest'},
            'identidade Docker verificada ausente')
        c.require(identity['version'] == chosen['version'] and identity['channel'] == chosen['channel'],
                  'identidade Docker diverge da versão/canal selecionados')
        c.require(identity['platform'] == 'linux/' + arch, 'plataforma Docker diverge da arquitetura do host')
        c.require(isinstance(identity['index_digest'], str)
                  and re.fullmatch(r'sha256:[0-9a-f]{64}', identity['index_digest']),
                  'digest do índice OCI inválido')
        c.require(isinstance(identity['platform_digest'], str)
                  and re.fullmatch(r'sha256:[0-9a-f]{64}', identity['platform_digest']),
                  'digest da plataforma OCI inválido')
        reference = t.IMAGE_REPOSITORY + '@' + identity['index_digest']
        environment.update({
            'CONTABASE_INSTALL_MODE': 'image',
            'CONTABASE_IMAGE_INDEX_DIGEST': identity['index_digest'],
            'CONTABASE_IMAGE_PLATFORM': identity['platform'],
            'CONTABASE_IMAGE_PLATFORM_DIGEST': identity['platform_digest'],
            'CONTABASE_IMAGE_REFERENCE': reference,
            'CONTABASE_IMAGE_PROOF_SOURCE': 'bootstrap-catalog'})
    elif method == 'release':
        identity = prepared.identity
        c.require(isinstance(identity, dict) and set(identity) == {
            'version', 'channel', 'asset', 'platform', 'payload_sha256', 'checksums_sha256'},
            'identidade Release verificada ausente')
        c.require(identity['version'] == chosen['version'] and identity['channel'] == chosen['channel'],
                  'identidade Release diverge da versão/canal selecionados')
        c.require(identity['platform'] == 'linux/' + arch, 'plataforma Release diverge da arquitetura do host')
        c.require(identity['asset'] == 'contabase-linux-' + arch + '.tar.gz',
                  'artifact Release diverge da arquitetura do host')
        c.require(isinstance(identity['payload_sha256'], str)
                  and re.fullmatch(r'[0-9a-f]{64}', identity['payload_sha256']),
                  'digest do artifact Release inválido')
        c.require(isinstance(identity['checksums_sha256'], str)
                  and re.fullmatch(r'[0-9a-f]{64}', identity['checksums_sha256']),
                  'digest de checksums Release inválido')
        artifact = root / identity['asset']
        checksums = root / 'checksums.txt'
        c.require(artifact.is_file() and not artifact.is_symlink()
                  and checksums.is_file() and not checksums.is_symlink(),
                  'payload Release preparado ausente')
        c.require(digest_file(artifact) == identity['payload_sha256']
                  and digest_file(checksums) == identity['checksums_sha256'],
                  'payload Release diverge da identidade verificada')
        library = root / 'lib/contabase-bootstrap-adapter.sh'
        update_wrapper = root / 'lib/contabase-update-wrapper.sh'
        c.require(library.is_file() and not library.is_symlink()
                  and update_wrapper.is_file() and not update_wrapper.is_symlink(),
                  'biblioteca do adaptador Release ausente')
        environment.update({
            'CONTABASE_ARTIFACT_NAME': identity['asset'],
            'CONTABASE_ARTIFACT_PLATFORM': identity['platform'],
            'CONTABASE_ARTIFACT_SHA256': identity['payload_sha256'],
            'CONTABASE_CHECKSUMS_SHA256': identity['checksums_sha256'],
            'CONTABASE_ARTIFACT_PATH': str(artifact),
            'CONTABASE_CHECKSUMS_PATH': str(checksums),
            'CONTABASE_ADAPTER_LIB_SHA256': digest_file(library),
            'CONTABASE_UPDATE_WRAPPER_SHA256': digest_file(update_wrapper)})
    elif method == 'source':
        identity = prepared.identity
        c.require(isinstance(identity, dict) and set(identity) == {
            'version', 'channel', 'commit', 'payload_sha256', 'archive'},
            'identidade Source verificada ausente')
        c.require(identity['version'] == chosen['version'] and identity['channel'] == chosen['channel'],
                  'identidade Source diverge da versão/canal selecionados')
        c.require(identity['commit'] == chosen['commit'], 'commit Source diverge do catálogo')
        c.require(identity['archive'] == 'github-tarball', 'origem Source inválida')
        c.require(isinstance(identity['payload_sha256'], str)
                  and re.fullmatch(r'[0-9a-f]{64}', identity['payload_sha256']),
                  'digest do archive Source inválido')
        archive = prepared.archive
        c.require(isinstance(archive, Path) and archive.is_file() and not archive.is_symlink(),
                  'archive Source preparado ausente')
        c.require(digest_file(archive) == identity['payload_sha256'],
                  'archive Source diverge da identidade verificada')
        library = root / 'scripts/lib/contabase-bootstrap-adapter.sh'
        c.require(library.is_file() and not library.is_symlink(),
                  'biblioteca do adaptador Source ausente')
        environment.update({
            'CONTABASE_SOURCE_ARCHIVE': str(archive),
            'CONTABASE_SOURCE_ARCHIVE_SHA256': identity['payload_sha256'],
            'CONTABASE_SOURCE_ARCHIVE_KIND': identity['archive'],
            'CONTABASE_ADAPTER_LIB_SHA256': digest_file(library)})
    else:
        raise c.Rejected('método de instalação inválido')
    return Invocation(('bash', str(helper)), root, environment)


# Release activation passed its independent gate on 2026-11-19: standalone and
# guided installation evidence exists for beta.9 (umask 022) and for the patched
# installer under umask 077. Source has no supported updater and stays blocked.
METHOD_BLOCKS = {
    'source': 'Source Bootstrap bloqueado: sem contrato de atualização suportado; use Source legado separadamente',
}


def method_gate(method):
    c.require(method in ('docker', 'release', 'source'), 'método desconhecido: despacho bloqueado')
    c.require(method not in METHOD_BLOCKS, method + ': ' + METHOD_BLOCKS.get(method, ''))


def dispatch(command, method):
    method_gate(method)
    c.require(isinstance(command, Invocation), 'invocação ' + method + ' verificada ausente')
    helper = command.cwd / ('install-contabase-release.sh' if method == 'release'
                            else 'scripts/install-contabase-' + method + '.sh')
    c.require(command.argv == ('bash', str(helper)) and helper.is_file() and not helper.is_symlink(),
              'argv/helper do método divergente')
    c.require(digest_file(helper) == command.environment.get('CONTABASE_HELPER_SHA256'),
              'helper alterado depois da preparação')
    print('Executando instalador verificado. Aguarde o healthcheck; valores de secrets não serão exibidos.', flush=True)
    # Do not inherit HOME, Docker credentials, Bash startup files, tracing or secrets.
    with tempfile.TemporaryDirectory(prefix='contabase-execution-') as home:
        os.chmod(home, 0o700)
        environment = dict(command.environment, HOME=home, TMPDIR=home, CURL_HOME=home,
                           LANG='C', LC_ALL='C', GIT_CONFIG_NOSYSTEM='1',
                           GIT_CONFIG_GLOBAL=os.devnull, GIT_TERMINAL_PROMPT='0')
        process = None
        try:
            process = subprocess.Popen(command.argv, cwd=command.cwd, env=environment,
                                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                       stderr=subprocess.DEVNULL, shell=False, start_new_session=True)
            status = process.wait()
        except BaseException:
            if process is not None and process.poll() is None:
                try:
                    os.killpg(process.pid, signal.SIGTERM)
                except ProcessLookupError:
                    pass
                try:
                    process.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    try:
                        os.killpg(process.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                    process.wait()
            raise
        c.require(status == 0, 'instalador ' + method + ' falhou ou healthcheck não ficou saudável; '
                  'preserve diretórios, configurações e dados criados. Nenhum retorno automático foi executado')
    config = Path(environment['CONTABASE_CONFIG_DIR']) / ('.env.docker' if method == 'docker' else 'contabase.env')
    print('Instalação concluída com healthcheck aprovado pelo instalador verificado.')
    print('Primeiro acesso: ' + environment['APP_BASE_URL'].rstrip('/') + '/setup')
    print('Consulte CONTABASE_SETUP_TOKEN localmente em ' + str(config) + ' (0600); não compartilhe o valor.')
    if method == 'docker':
        print('Após criar o administrador, remova o token do arquivo usando sudo e recrie o serviço com o mesmo Compose:')
        print('  cd ' + environment['CONTABASE_INSTALL_DIR'])
        print('  sudo docker compose -f docker-compose.image.yml up -d --force-recreate')
    else:
        print('Após criar o administrador, remova o token do arquivo e execute: sudo systemctl restart contabase')
    print('Atualização das instalações gerenciadas: sudo contabase-update. Sem rollback automático.')


def main(argv=None, net=None, console=None, probe=None, environ=None):
    args = arguments(argv)
    resolve_inputs(args, os.environ if environ is None else environ)
    if console is None:
        console = Console(sys.stdin if sys.stdin.isatty() else None)
        if console.stream is None and sys.stdout.isatty() and not args.non_interactive:
            try:
                console.stream = open('/dev/tty', encoding='utf-8')
            except OSError:
                pass
    c.require(args.non_interactive or console.stream is not None, 'sem TTY: forneça --non-interactive, --yes e todos os parâmetros')
    net, probe = net or t.Network(), probe or Probe()
    arch = target_platform()
    print('CONTA BASE — INSTALAÇÃO\nCanal: ' + args.channel.capitalize())
    manifest, catalog = manifests(net, args.channel)
    while True:
        version = select_version(args, manifest, catalog, console)
        method = args.method or method_menu(console)
        if method:
            break
        args.version = None
    chosen = selection(manifest, catalog, version, method, arch)
    network = network_config(args, console, method)
    directories = paths(args, method, console)
    probe.existing(directories, Path.cwd())
    probe.port(network.port)
    missing = probe.dependencies(method)
    print('\nResumo antes de instalar:')
    for label, value in (
            ('Canal', args.channel), ('Versão exata', version), ('Método', method), ('Sistema/arquitetura', 'Linux/' + arch),
            ('URL de acesso', network.base_url), ('Perfil', network.profile), ('Porta do host', network.port),
            ('Porta interna', network.internal_port), ('Bind previsto', network.bind),
            ('APP_BASE_URL', network.base_url), ('ALLOWED_HOSTS', network.allowed_hosts),
            ('TRUSTED_PROXIES', network.trusted_proxies or '(nenhum)'), ('CONTABASE_ACCESS_MODE', network.access_mode),
            ('Instalação', directories.install), ('Dados', directories.data), ('Configuração', directories.config),
            ('Dependências ausentes', ', '.join(missing) or '(nenhuma)'),
            ('Dependências a instalar automaticamente', '(nenhuma)'),
            ('Alterações futuras do método', {'docker': 'checkout persistente, configuração protegida, volume e Compose',
                                             'release': 'bundle, configuração protegida, dados e unit systemd',
                                             'source': 'checkout persistente, build, bundle, configuração protegida, dados e unit systemd'}[method]),
            ('Homologação do método', {'docker': 'execução exige catálogo homologado e identidade oficial verificada; E2E final pendente',
                                       'release': 'catálogo homologado e identidade oficial verificada; instalação guiada homologada',
                                       'source': METHOD_BLOCKS['source']}[method]),
            ('Estado atual', 'Docker condicionado à admissão; Source Bootstrap permanece bloqueado por contrato')):
        print('  ' + label + ': ' + str(value))
    if args.plan:
        print('Plano concluído. Não é prova de instalação ou homologação; nenhum payload foi baixado.')
        return 0
    if not args.non_interactive and console.ask(('Confirmar preparação temporária? ' if args.prepare_only else 'Confirmar instalação nos diretórios acima? ') + 'Digite INSTALAR (ou cancelar):') != 'INSTALAR':
        raise Cancelled()
    c.require(chosen is not None, 'catálogo ausente: recomendação preservada; preparação/instalação aguarda provas de admissão, sem dados inventados')
    c.require(not missing, 'dependências ausentes: instale-as separadamente com consentimento próprio')
    if not args.prepare_only:
        method_gate(method)
    # Repeat read-only detection after confirmation, immediately before temporary preparation.
    probe.existing(directories, Path.cwd())
    probe.port(network.port)
    with tempfile.TemporaryDirectory(prefix='contabase-bootstrap-') as temporary:
        os.chmod(temporary, 0o700)
        prepared = t.prepare(net, manifest, chosen, method, arch, Path(temporary))
        command = invocation(chosen, method, prepared, network, directories, arch)
        if args.prepare_only:
            print('Preparação verificada para ' + version + '. Helper preservado; temporários serão removidos. Instalação não executada.')
            return 0
        probe.existing(directories, Path.cwd())
        probe.port(network.port)
        dispatch(command, method)
    return 0


def interrupted(_signum, _frame):
    raise Cancelled()


if __name__ == '__main__':
    for signum in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(signum, interrupted)
    try:
        sys.exit(main())
    except (Cancelled, KeyboardInterrupt):
        print('Interrompido. Se a instalação começou, preserve os diretórios, configurações e dados criados; confira o serviço antes de continuar.')
        sys.exit(2)
    except (c.Rejected, t.Missing, OSError, ValueError, UnicodeError, KeyError, TypeError, AttributeError, tarfile.TarError) as error:
        # Never render a response body, inherited environment or raw subprocess output.
        message = str(error) if isinstance(error, c.Rejected) else 'entrada, metadado ou arquivo indisponível/inválido'
        print('Erro: ' + message, file=sys.stderr)
        sys.exit(1)
