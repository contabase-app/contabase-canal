"""Offline/synthetic tests: no installed helper is executed, no host service is mutated."""

import ast
from contextlib import redirect_stderr, redirect_stdout
import copy
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch
import urllib.request

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'public/bootstrap'))
import contract as c
import engine as e
import transport as t

VERSION = 'v2.3.0-beta.10'
COMMIT = 'b' * 40
SENTINEL = 'SYNTHETIC-SECRET-MUST-NEVER-LEAVE-LOCAL-ENV'


def digest(payload):
    return hashlib.sha256(payload).hexdigest()


def entry(version=VERSION):
    proof = {'payload_sha256': 'a' * 64, 'evidence_id': 'synthetic-only'}
    return {'version': version, 'channel': c.channel_for(version), 'commit': COMMIT,
            'published_at': '2000-01-01T00:00:00Z', 'state': 'homologated',
            'methods': {m: {a: dict(proof, **extra) for a in ('amd64', 'arm64')}
                        for m, extra in (('docker', {'index_sha256': 'c' * 64}),
                                         ('release', {'checksums_sha256': 'd' * 64}), ('source', {}))},
            'updater_manifest_sha256': 'e' * 64}


class FakeNetwork:
    def __init__(self, catalog=True):
        self.manifest = {'schema_version': 1, 'channel': 'beta', 'version': VERSION,
                         'release_type': 'beta', 'published_at': '2000-01-01T00:00:00Z',
                         'commit': COMMIT, 'updater_manifest_sha256': 'e' * 64}
        self.catalog = {'schema_version': 1, 'releases': [entry(), entry('v2.3.0-beta.9')]} if catalog else None
        self.requests, self.payloads = [], {}
        self.release = {'tag_name': VERSION, 'draft': False, 'prerelease': True,
                        'published_at': self.manifest['published_at'], 'assets': []}

    def document(self, url):
        self.requests.append((url, {}))
        if url == t.SITE + '/channels/beta.json':
            return copy.deepcopy(self.manifest)
        if url == t.SITE + '/channels/stable.json':
            stable = dict(self.manifest, channel='stable', release_type='stable',
                          version=None, published_at=None)
            stable.pop('commit', None)
            stable.pop('updater_manifest_sha256', None)
            return stable
        if url == t.SITE + '/channels/releases-v1.json':
            if self.catalog is None:
                raise t.Missing()
            return copy.deepcopy(self.catalog)
        if url == t.API + '/releases/tags/' + VERSION:
            return copy.deepcopy(self.release)
        if url == t.API + '/commits/' + VERSION:
            return {'sha': COMMIT}
        if url.startswith('https://ghcr.io/token?'):
            return {'token': SENTINEL}
        raise AssertionError('unexpected synthetic request: ' + url)

    def fetch(self, url, destination=None, limit=1048576, headers=None):
        t.allowed(url)
        self.requests.append((url, headers or {}))
        payload = self.payloads[url]
        if isinstance(payload, Exception):
            if destination:
                destination.write_bytes(b'partial')
            raise payload
        if destination:
            destination.write_bytes(payload)
            return None
        return payload


class FakeProbe:
    def __init__(self, existing=False, missing=None):
        self.occupied, self.missing = existing, missing or []
        self.inspections = 0

    def existing(self, _paths, _cwd):
        self.inspections += 1
        c.require(not self.occupied, 'instalação existente: use atualização explícita')

    def port(self, _port):
        pass

    def dependencies(self, _method):
        return self.missing


class WizardTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='contabase-test-')
        self.root = Path(self.temp.name).resolve()
        self.addCleanup(self.temp.cleanup)
        self.net, self.probe = FakeNetwork(), FakeProbe()

    def flags(self, method='release'):
        return ['--channel', 'beta', '--version', VERSION, '--method', method,
                '--profile', 'local', '--port', '18080', '--install-dir', str(self.root / 'bundle'),
                '--data-dir', str(self.root / ('bundle/data' if method == 'docker' else 'state')),
                '--config-dir', str(self.root / ('bundle' if method == 'docker' else 'config')),
                '--non-interactive', '--yes']

    def execute(self, flags, console=None, env=None):
        output = io.StringIO()
        with redirect_stdout(output), redirect_stderr(output), patch.object(e, 'target_platform', return_value='arm64'):
            result = e.main(flags, self.net, console or e.Console(), self.probe, env or {})
        return result, output.getvalue()

    def test_f3c_authenticated_manifest_and_catalog_are_consumed(self):
        result, output = self.execute(self.flags('docker') + ['--plan'])
        self.assertEqual(result, 0)
        self.assertIn(VERSION, output)

    def test_beta8_manifest_without_identity_is_rejected(self):
        for missing in (('commit',), ('updater_manifest_sha256',),
                        ('commit', 'updater_manifest_sha256')):
            with self.subTest(missing=missing):
                self.net = FakeNetwork()
                for key in missing:
                    del self.net.manifest[key]
                with self.assertRaises(c.Rejected):
                    self.execute(self.flags('docker') + ['--plan'])

    def test_dynamic_recommendation_and_frozen_version_in_summary(self):
        result, output = self.execute(self.flags() + ['--plan'])
        self.assertEqual(result, 0)
        self.assertIn(VERSION, output)
        self.assertNotIn('beta.7', output)
        self.assertFalse((self.root / 'bundle').exists())
        self.assertEqual(len(self.net.requests), 2)

    def test_stable_null_blocks_even_with_explicit_pin(self):
        flags = self.flags()
        flags[1], flags[3] = 'stable', 'v2.3.0'
        with self.assertRaisesRegex(c.Rejected, 'Stable'):
            self.execute(flags)
        self.assertEqual(len(self.net.requests), 1)

    def test_no_catalog_recommendation_remains_selectable_without_fabrication(self):
        self.net = FakeNetwork(catalog=False)
        result, output = self.execute(self.flags() + ['--plan'])
        self.assertEqual(result, 0)
        self.assertIn('Histórico', output)
        self.assertIn(VERSION, output)
        with self.assertRaisesRegex(c.Rejected, 'catálogo ausente'):
            self.execute(self.flags())
        self.assertTrue(all('/channels/' in url for url, _ in self.net.requests))

    def test_absent_catalog_never_permits_previous_pin(self):
        self.net = FakeNetwork(catalog=False)
        flags = self.flags(); flags[3] = 'v2.3.0-beta.9'
        with self.assertRaises(c.Rejected):
            self.execute(flags + ['--plan'])

    def test_catalog_malformed_or_network_failure_is_not_absence(self):
        self.net.catalog = {'schema_version': True, 'releases': []}
        with self.assertRaises(c.Rejected):
            self.execute(self.flags() + ['--plan'])
        with patch.object(self.net, 'document', side_effect=c.Rejected('network offline')):
            with self.assertRaises(c.Rejected):
                self.execute(self.flags() + ['--plan'])

    def test_method_architecture_and_recommendation_mismatch_never_fallback(self):
        del self.net.catalog['releases'][0]['methods']['release']['arm64']
        with self.assertRaises(c.Rejected):
            self.execute(self.flags() + ['--plan'])
        self.net = FakeNetwork()
        self.net.catalog['releases'].append(entry('v2.3.0-beta.11'))
        with self.assertRaises(c.Rejected):
            self.execute(self.flags() + ['--plan'])

    def test_branch_invalid_semver_and_cross_channel_rejected_before_network(self):
        for value in ('main', 'beta', 'dev', 'stable', 'latest', 'v01.0.0', 'v2.3.0-beta.01',
                      'v2.3.0-internal.1', 'v2.3.0+build', 'v2.3.0', VERSION + ';touch /tmp/unsafe'):
            flags = self.flags(); flags[3] = value
            with self.subTest(value=value), self.assertRaises(c.Rejected):
                self.execute(flags)
        self.assertEqual(self.net.requests, [])

    def test_arbitrary_origin_and_insecure_override_rejected(self):
        for env in ({'CONTABASE_RAW_BASE': 'https://evil.example'},
                    {'CONTABASE_CHANNEL_BASE': 'http://localhost:9999'},
                    {'CONTABASE_REPO': 'https://github.com/evil/repository'},
                    {'CONTABASE_ALLOW_INSECURE_CHANNEL': '1'}):
            with self.subTest(env=env), self.assertRaises(c.Rejected):
                self.execute(self.flags(), env=env)
        self.assertEqual(self.net.requests, [])

    def test_no_tty_and_incomplete_headless_never_interact_or_install(self):
        for flags in ([], ['--non-interactive'], ['--yes'], ['--non-interactive', '--yes']):
            with self.subTest(flags=flags), self.assertRaises(c.Rejected):
                self.execute(flags)
        self.assertEqual(self.net.requests, [])

    def test_interactive_cancel_before_method_has_no_mutation(self):
        with self.assertRaises(e.Cancelled):
            self.execute(['--channel', 'beta'], e.Console(io.StringIO('3\n')))
        self.assertEqual(list(self.root.iterdir()), [])
        self.assertEqual(self.probe.inspections, 0)

    def test_version_history_and_back_navigation(self):
        answers = io.StringIO('2\nv2.3.0-beta.9\n4\n1\n2\n')
        console = e.Console(answers)
        with redirect_stdout(io.StringIO()):
            args = e.arguments(['--channel', 'beta'])
            self.assertEqual(e.select_version(args, self.net.manifest, self.net.catalog, console), 'v2.3.0-beta.9')
            self.assertIsNone(e.method_menu(console))
            self.assertEqual(e.select_version(args, self.net.manifest, self.net.catalog, console), VERSION)
            self.assertEqual(e.method_menu(console), 'release')

    def test_existing_installation_blocks_before_preparation(self):
        sentinel = self.root / 'untouched'; sentinel.write_text(SENTINEL)
        self.probe.occupied = True
        with patch.object(t, 'prepare') as prepare, self.assertRaisesRegex(c.Rejected, 'existente'):
            self.execute(self.flags())
        prepare.assert_not_called()
        self.assertEqual(sentinel.read_text(), SENTINEL)

    def test_missing_dependencies_never_trigger_dependency_installation(self):
        self.probe.missing = ['docker']
        with patch.object(t, 'prepare') as prepare, self.assertRaisesRegex(c.Rejected, 'dependências'):
            self.execute(self.flags('docker'))
        prepare.assert_not_called()

    def test_cancel_at_final_confirmation_never_prepares(self):
        flags = self.flags()[:-2]
        with patch.object(t, 'prepare') as prepare, self.assertRaises(e.Cancelled):
            self.execute(flags, e.Console(io.StringIO('N\n')))
        prepare.assert_not_called()

    def test_prepare_only_cleans_temp_and_keeps_exact_helper_arguments(self):
        captured = {}
        def prepare(_net, _manifest, chosen, method, _arch, root):
            captured.update(root=root, version=chosen['version'])
            artifact = b'synthetic artifact'
            checksums = (digest(artifact) + '  contabase-linux-arm64.tar.gz\n').encode()
            (root / 'install-contabase-release.sh').write_text('#!/bin/bash\nexit 99\n')
            (root / 'contabase-linux-arm64.tar.gz').write_bytes(artifact)
            (root / 'checksums.txt').write_bytes(checksums)
            (root / 'lib').mkdir()
            (root / 'lib/contabase-bootstrap-adapter.sh').write_text('# synthetic\n')
            (root / 'lib/contabase-update-wrapper.sh').write_text('# synthetic\n')
            self.net.manifest['version'] = 'v2.3.0-beta.11'
            return t.Prepared(root, {'version': VERSION, 'channel': 'beta',
                                     'asset': 'contabase-linux-arm64.tar.gz', 'platform': 'linux/arm64',
                                     'payload_sha256': digest(artifact),
                                     'checksums_sha256': digest(checksums)})
        original = e.invocation
        def invocation(*args):
            result = original(*args); captured['invocation'] = result
            return result
        with patch.object(t, 'prepare', side_effect=prepare), patch.object(e, 'invocation', side_effect=invocation), patch.object(e, 'dispatch') as dispatch:
            result, output = self.execute(self.flags() + ['--prepare-only'], env={'AUTH_ENCRYPTION_KEY': SENTINEL, 'SECURITY_MASTER_KEY': SENTINEL, 'CONTABASE_SETUP_TOKEN': SENTINEL})
        self.assertEqual(result, 0)
        self.assertEqual(captured['version'], VERSION)
        self.assertEqual(captured['invocation'].environment['CONTABASE_VERSION'], VERSION)
        self.assertEqual(captured['invocation'].environment['CONTABASE_FEATURE_INVESTMENTS'], 'false')
        self.assertNotIn(SENTINEL, str(captured['invocation'].environment))
        self.assertNotIn(SENTINEL, output)
        self.assertNotIn(SENTINEL, str(self.net.requests))
        self.assertFalse(captured['root'].exists())
        dispatch.assert_not_called()
        self.assertEqual(self.probe.inspections, 2)

    def test_failed_download_and_interruption_clean_owned_temporary_only(self):
        for failure in (c.Rejected('synthetic timeout'), e.Cancelled()):
            captured = []
            sentinel = self.root / 'retained'; sentinel.write_text(SENTINEL)
            def fail(_net, _manifest, _chosen, _method, _arch, root):
                captured.append(root)
                (root / 'partial').write_text('partial download')
                raise failure
            with patch.object(t, 'prepare', side_effect=fail), self.assertRaises(type(failure)):
                self.execute(self.flags() + ['--prepare-only'])
            self.assertFalse(captured[0].exists())
            self.assertEqual(sentinel.read_text(), SENTINEL)

    def test_dispatch_has_no_installer_execution_bypass(self):
        with patch.object(subprocess, 'run') as run:
            for method in ('docker', 'release', 'source'):
                with self.assertRaisesRegex(c.Rejected, method):
                    e.dispatch(None, method)
        run.assert_not_called()

    def test_entry_channel_and_environment_cannot_silently_change_selection(self):
        with self.assertRaises(c.Rejected):
            self.execute(self.flags() + ['--entry-channel', 'stable'])
        with self.assertRaises(c.Rejected):
            self.execute(self.flags(), env={'CONTABASE_VERSION': 'v2.3.0-beta.9'})

    def test_linux_and_supported_architecture_validation(self):
        for system, machine in (('Darwin', 'arm64'), ('Linux', 'riscv64')):
            with patch.object(e.platform, 'system', return_value=system), patch.object(e.platform, 'machine', return_value=machine), self.assertRaises(c.Rejected):
                e.target_platform()


class NetworkAndDiscoveryTests(unittest.TestCase):
    def config(self, *flags):
        return e.network_config(e.arguments(list(flags)), e.Console(), 'docker')

    def test_local_and_lan_separate_host_from_container_port(self):
        config = self.config('--profile', 'local', '--port', '18080')
        self.assertEqual((config.port, config.internal_port, config.bind), (18080, 8080, '127.0.0.1'))
        self.assertEqual(config.access_mode, 'local-docker')
        config = self.config('--profile', 'lan', '--port', '18081', '--lan-ip', '192.168.1.20')
        self.assertEqual(config.base_url, 'http://192.168.1.20:18081')
        self.assertEqual(config.access_mode, 'lan')
        release = e.network_config(e.arguments(['--profile', 'local', '--port', '18080']), e.Console(), 'release')
        self.assertEqual(release.access_mode, 'local')

    def test_proxy_tunnel_and_advanced_are_explicit(self):
        for profile in ('proxy', 'tunnel', 'advanced'):
            config = self.config('--profile', profile, '--port', '18080', '--base-url', 'https://money.example.test', '--trusted-proxies', '127.0.0.1,::1')
            self.assertEqual(config.access_mode, 'proxy')
            self.assertEqual(config.trusted_proxies, '127.0.0.1/32,::1/128')

    def test_insecure_public_http_wildcard_hosts_and_broad_proxies_rejected(self):
        cases = [('--profile', 'lan', '--port', '18080', '--lan-ip', ip)
                 for ip in ('8.8.8.8', '127.0.0.1', '169.254.1.2', '192.168.1.1;id')]
        cases += [('--profile', 'advanced', '--port', '18080', '--base-url', url)
                  for url in ('http://money.example.test:18080', 'https://user:pass@money.example.test',
                              'https://money.example.test/path', 'https://money.example.test#x')]
        cases += [('--profile', 'proxy', '--port', '18080', '--base-url', 'https://money.example.test', '--trusted-proxies', proxy)
                  for proxy in ('0.0.0.0/0', '10.0.0.0/8', '::/0', '8.8.8.8', '')]
        cases += [('--profile', 'local', '--port', '18080', '--allowed-hosts', '*'),
                  ('--profile', 'local', '--port', '70000')]
        for flags in cases:
            with self.subTest(flags=flags), self.assertRaises(c.Rejected):
                self.config(*flags)

    def test_busy_port_is_detected_using_real_loopback_socket(self):
        with socket.socket() as listener:
            listener.bind(('127.0.0.1', 0)); listener.listen()
            with self.assertRaises(c.Rejected):
                e.Probe().port(listener.getsockname()[1])

    def test_existing_directory_or_symlink_never_written(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            data = root / 'data'; data.mkdir()
            (data / 'synthetic.sqlite-wal').write_text(SENTINEL)
            paths = e.Paths(root / 'bundle', data, root / 'config')
            with self.assertRaises(c.Rejected):
                e.Probe().existing(paths, root)
            self.assertEqual((data / 'synthetic.sqlite-wal').read_text(), SENTINEL)
            link = root / 'link'; link.symlink_to(data)
            with self.assertRaises(c.Rejected):
                e.safe_path(str(link / 'new'))

    def test_unrelated_named_container_using_same_mount_blocks(self):
        paths = e.Paths(Path('/opt/new-contabase-test'), Path('/var/lib/new-contabase-test'), Path('/etc/new-contabase-test'))
        containers = [{'Name': '/unrelated', 'Config': {'Labels': {}}, 'Mounts': [{'Source': str(paths.data)}]}]
        probe = e.Probe()
        with patch.object(e.shutil, 'which', side_effect=lambda name, path=None: '/usr/bin/docker' if name == 'docker' else None), patch.object(e.Path, 'exists', return_value=False), patch.object(e.Path, 'is_symlink', return_value=False), patch.object(probe, 'command', side_effect=['a' * 12, json.dumps(containers)]), self.assertRaises(c.Rejected):
            probe.existing(paths, Path('/empty'))

    def test_existing_systemd_service_and_failed_inspection_block(self):
        paths = e.Paths(Path('/opt/new-contabase-test'), Path('/var/lib/new-contabase-test'), Path('/etc/new-contabase-test'))
        probe = e.Probe()
        for state in ('loaded', 'masked', 'ambiguous'):
            with patch.object(e.shutil, 'which', return_value='/usr/bin/systemctl'), patch.object(e.Path, 'exists', return_value=False), patch.object(e.Path, 'is_symlink', return_value=False), patch.object(probe, 'command', return_value=state), self.assertRaises(c.Rejected):
                probe.existing(paths, Path('/empty'))


class PreparationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='contabase-preparation-')
        self.root = Path(self.temp.name).resolve()
        self.addCleanup(self.temp.cleanup)
        self.net = FakeNetwork()
        self.chosen = self.net.catalog['releases'][0]
        self.git_calls = []

    def git(self, arguments, _root):
        self.git_calls.append(arguments)
        if 'rev-parse' in arguments:
            return (COMMIT + '\n').encode()
        if 'ls-tree' in arguments:
            return b'100644 blob aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa\tVERSION\n'
        if 'checkout' in arguments:
            repository = self.root / 'checkout'
            for path, payload in self.checkout_files().items():
                target = repository / path
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(payload)
            for name in ('scripts/lib', 'templates', 'assets', 'internal', 'cmd'):
                (repository / name).mkdir(parents=True, exist_ok=True)
        return b''

    def checkout_files(self):
        return {'VERSION': VERSION.encode(), 'docker-compose.yml': b'services: {}\n',
                'Dockerfile': b'FROM scratch\n', '.env.docker.example': b'CONTABASE_FEATURE_INVESTMENTS=false\n',
                'go.mod': b'module example.test/synthetic\n', 'package-lock.json': b'{}\n',
                'scripts/install-contabase-docker.sh': b'#!/bin/bash\nexit 99\n',
                'scripts/install-contabase-source.sh': b'#!/bin/bash\nexit 99\n'}

    def test_docker_verified_index_platform_and_complete_tag_checkout(self):
        manifest = b'{"schemaVersion":2}'
        index = json.dumps({'schemaVersion': 2, 'mediaType': 'application/vnd.oci.image.index.v1+json',
                            'manifests': [{'platform': {'os': 'linux', 'architecture': 'arm64'},
                                           'digest': 'sha256:' + digest(manifest)}]}).encode()
        proof = self.chosen['methods']['docker']['arm64']
        proof.update(payload_sha256=digest(manifest), index_sha256=digest(index))
        self.net.payloads = {t.REGISTRY + VERSION: index, t.REGISTRY + 'sha256:' + digest(manifest): manifest}
        prepared = t.prepare(self.net, self.net.manifest, self.chosen, 'docker', 'arm64', self.root, self.git)
        checkout = prepared.root
        self.assertEqual(prepared.identity['index_digest'], 'sha256:' + digest(index))
        self.assertEqual(prepared.identity['platform_digest'], 'sha256:' + digest(manifest))
        self.assertEqual(prepared.identity['platform'], 'linux/arm64')
        self.assertTrue((checkout / 'scripts/lib').is_dir())
        self.assertTrue((checkout / 'Dockerfile').is_file())
        self.assertTrue(any('refs/tags/' + VERSION in args for args in self.git_calls))
        self.assertTrue(any('--detach' in args for args in self.git_calls))
        for url, headers in self.net.requests:
            self.assertNotIn(SENTINEL, url)
            if headers.get('Authorization'):
                self.assertTrue(url.startswith(t.REGISTRY))

    def test_docker_verified_digest_is_the_only_image_identity_propagated(self):
        manifest = b'{"schemaVersion":2}'
        index = json.dumps({'schemaVersion': 2, 'mediaType': 'application/vnd.oci.image.index.v1+json',
                            'manifests': [{'platform': {'os': 'linux', 'architecture': 'arm64'},
                                           'digest': 'sha256:' + digest(manifest)}]}).encode()
        proof = self.chosen['methods']['docker']['arm64']
        proof.update(payload_sha256=digest(manifest), index_sha256=digest(index))
        self.net.payloads = {t.REGISTRY + VERSION: index, t.REGISTRY + 'sha256:' + digest(manifest): manifest}
        prepared = t.prepare(self.net, self.net.manifest, self.chosen, 'docker', 'arm64', self.root, self.git)
        network = e.NetworkConfig('local', 18080, 'http://localhost:18080', 'localhost,127.0.0.1,::1',
                                  '', 'local-docker', '127.0.0.1', 8080)
        directories = e.Paths(self.root / 'install', self.root / 'install/data', self.root / 'install')
        command = e.invocation(self.chosen, 'docker', prepared, network, directories, 'arm64')
        environment = command.environment
        self.assertEqual(environment['CONTABASE_INSTALL_MODE'], 'image')
        self.assertEqual(environment['CONTABASE_IMAGE_INDEX_DIGEST'], 'sha256:' + digest(index))
        self.assertEqual(environment['CONTABASE_IMAGE_PLATFORM'], 'linux/arm64')
        self.assertEqual(environment['CONTABASE_IMAGE_PLATFORM_DIGEST'], 'sha256:' + digest(manifest))
        self.assertEqual(environment['CONTABASE_IMAGE_REFERENCE'],
                         'ghcr.io/contabase-app/contabase@sha256:' + digest(index))
        self.assertEqual(environment['CONTABASE_IMAGE_PROOF_SOURCE'], 'bootstrap-catalog')
        self.assertEqual(environment['CONTABASE_BOOTSTRAP_CHECKOUT'], str(prepared.root))
        self.assertEqual(environment['CONTABASE_CONFIRM_INSTALL'], 'INSTALAR')
        self.assertEqual(environment['CONTABASE_COMMIT'], COMMIT)
        self.assertEqual(environment['CONTABASE_HOST_BIND'], '127.0.0.1')
        self.assertEqual(environment['CONTABASE_INTERNAL_PORT'], '8080')
        self.assertNotIn(':beta', environment['CONTABASE_IMAGE_REFERENCE'])
        self.assertNotIn(':latest', environment['CONTABASE_IMAGE_REFERENCE'])

    def test_docker_identity_missing_tampered_or_wrong_platform_blocks_invocation(self):
        root = self.root / 'checkout'; (root / 'scripts').mkdir(parents=True)
        (root / 'scripts/install-contabase-docker.sh').write_text('#!/bin/bash\nexit 99\n')
        network = e.NetworkConfig('local', 18080, 'http://localhost:18080', 'localhost,127.0.0.1,::1',
                                  '', 'local-docker', '127.0.0.1', 8080)
        directories = e.Paths(self.root / 'install', self.root / 'install/data', self.root / 'install')
        identity = {'version': VERSION, 'channel': 'beta',
                    'index_digest': 'sha256:' + 'a' * 64, 'platform': 'linux/arm64',
                    'platform_digest': 'sha256:' + 'b' * 64}
        cases = [
            t.Prepared(root, None),
            t.Prepared(root, dict(identity, version='v2.3.0-beta.9')),
            t.Prepared(root, dict(identity, channel='stable')),
            t.Prepared(root, dict(identity, index_digest='sha256:short')),
            t.Prepared(root, dict(identity, platform_digest='a' * 64)),
            t.Prepared(root, dict(identity, platform='linux/amd64')),
            t.Prepared(root, dict(identity, extra='x')),
        ]
        for prepared in cases:
            with self.subTest(prepared=prepared), self.assertRaises(c.Rejected):
                e.invocation(self.chosen, 'docker', prepared, network, directories, 'arm64')

    def test_docker_index_requires_oci_type_and_platform_digest_format(self):
        manifest = b'{"schemaVersion":2}'
        for document in (
                {'schemaVersion': 2, 'manifests': [{'platform': {'os': 'linux', 'architecture': 'arm64'},
                                                    'digest': 'sha256:' + digest(manifest)}]},
                {'schemaVersion': 2, 'mediaType': 'application/vnd.oci.image.index.v1+json',
                 'manifests': [{'platform': {'os': 'linux', 'architecture': 'arm64'}, 'digest': 'sha256:short'}]}):
            index = json.dumps(document).encode()
            proof = self.chosen['methods']['docker']['arm64']
            proof.update(payload_sha256=digest(manifest), index_sha256=digest(index))
            self.net.payloads = {t.REGISTRY + VERSION: index, t.REGISTRY + 'sha256:' + digest(manifest): manifest}
            with self.subTest(document=document), self.assertRaises(c.Rejected):
                t.verify_docker(self.net, self.chosen, 'arm64')

    def test_source_archive_digest_matches_full_git_checkout(self):
        stream = io.BytesIO()
        with tarfile.open(fileobj=stream, mode='w:gz') as archive:
            for name, payload in self.checkout_files().items():
                member = tarfile.TarInfo('synthetic-root/' + name); member.size = len(payload)
                archive.addfile(member, io.BytesIO(payload))
        payload = stream.getvalue()
        self.chosen['methods']['source']['arm64']['payload_sha256'] = digest(payload)
        self.net.payloads[t.API + '/tarball/' + COMMIT] = payload
        prepared = t.prepare(self.net, self.net.manifest, self.chosen, 'source', 'arm64', self.root, self.git)
        self.assertIsNotNone(prepared.identity)
        self.assertEqual(prepared.identity['payload_sha256'], digest(payload))
        self.assertEqual(prepared.identity['archive'], 'github-tarball')
        self.assertTrue((prepared.root / 'go.mod').is_file())
        self.assertTrue(any('rev-parse' in args for args in self.git_calls))

    def test_release_identity_is_propagated_and_tampering_blocks_invocation(self):
        root = self.root / 'release'
        (root / 'lib').mkdir(parents=True)
        (root / 'install-contabase-release.sh').write_text('#!/bin/bash\nexit 99\n')
        artifact = b'synthetic artifact'
        checksums = (digest(artifact) + '  contabase-linux-arm64.tar.gz\n').encode()
        (root / 'contabase-linux-arm64.tar.gz').write_bytes(artifact)
        (root / 'checksums.txt').write_bytes(checksums)
        (root / 'lib/contabase-bootstrap-adapter.sh').write_text('# lib\n')
        (root / 'lib/contabase-update-wrapper.sh').write_text('# wrapper\n')
        identity = {'version': VERSION, 'channel': 'beta', 'asset': 'contabase-linux-arm64.tar.gz',
                    'platform': 'linux/arm64', 'payload_sha256': digest(artifact),
                    'checksums_sha256': digest(checksums)}
        network = e.NetworkConfig('local', 18080, 'http://localhost:18080', 'localhost,127.0.0.1,::1',
                                  '', 'local', '127.0.0.1', 18080)
        directories = e.Paths(self.root / 'install', self.root / 'state', self.root / 'config')
        command = e.invocation(self.chosen, 'release', t.Prepared(root, identity), network, directories, 'arm64')
        environment = command.environment
        self.assertEqual(environment['CONTABASE_INSTALL_MODE'], 'initial')
        self.assertEqual(environment['CONTABASE_BOOTSTRAP_ADAPTER'], 'release')
        self.assertEqual(environment['CONTABASE_ARTIFACT_SHA256'], digest(artifact))
        self.assertEqual(environment['CONTABASE_CHECKSUMS_SHA256'], digest(checksums))
        self.assertEqual(environment['CONTABASE_ARTIFACT_PLATFORM'], 'linux/arm64')
        self.assertEqual(environment['CONTABASE_ARTIFACT_PATH'], str(root / 'contabase-linux-arm64.tar.gz'))
        self.assertEqual(environment['CONTABASE_NETWORK_PROFILE'], 'local')
        self.assertEqual(environment['CONTABASE_INTERNAL_PORT'], '18080')
        self.assertEqual(environment['CONTABASE_HELPER_SHA256'], digest((root / 'install-contabase-release.sh').read_bytes()))
        self.assertEqual(environment['CONTABASE_ADAPTER_LIB_SHA256'], digest((root / 'lib/contabase-bootstrap-adapter.sh').read_bytes()))
        self.assertEqual(environment['CONTABASE_UPDATE_WRAPPER_SHA256'], digest((root / 'lib/contabase-update-wrapper.sh').read_bytes()))
        self.assertNotIn('CONTABASE_SETUP_TOKEN', environment)
        for tampered in (
                dict(identity, asset='contabase-linux-amd64.tar.gz'),
                dict(identity, platform='linux/amd64'),
                dict(identity, payload_sha256='a' * 64),
                dict(identity, checksums_sha256='b' * 64),
                dict(identity, extra='x')):
            with self.subTest(tampered=tampered), self.assertRaises(c.Rejected):
                e.invocation(self.chosen, 'release', t.Prepared(root, tampered), network, directories, 'arm64')
        (root / 'contabase-linux-arm64.tar.gz').write_bytes(b'tampered')
        with self.assertRaises(c.Rejected):
            e.invocation(self.chosen, 'release', t.Prepared(root, identity), network, directories, 'arm64')

    def test_source_identity_is_propagated_and_tampering_blocks_invocation(self):
        root = self.root / 'source'
        (root / 'scripts/lib').mkdir(parents=True)
        (root / 'scripts/install-contabase-source.sh').write_text('#!/bin/bash\nexit 99\n')
        (root / 'scripts/lib/contabase-bootstrap-adapter.sh').write_text('# lib\n')
        archive = self.root / 'source.tar.gz'
        archive.write_bytes(b'synthetic source archive')
        identity = {'version': VERSION, 'channel': 'beta', 'commit': COMMIT,
                    'payload_sha256': digest(archive.read_bytes()), 'archive': 'github-tarball'}
        network = e.NetworkConfig('local', 18080, 'http://localhost:18080', 'localhost,127.0.0.1,::1',
                                  '', 'local', '127.0.0.1', 18080)
        directories = e.Paths(self.root / 'install', self.root / 'state', self.root / 'config')
        command = e.invocation(self.chosen, 'source', t.Prepared(root, identity, archive), network, directories, 'arm64')
        environment = command.environment
        self.assertEqual(environment['CONTABASE_INSTALL_MODE'], 'initial')
        self.assertEqual(environment['CONTABASE_BOOTSTRAP_ADAPTER'], 'source')
        self.assertEqual(environment['CONTABASE_SOURCE_ARCHIVE'], str(archive))
        self.assertEqual(environment['CONTABASE_SOURCE_ARCHIVE_SHA256'], digest(archive.read_bytes()))
        self.assertEqual(environment['CONTABASE_SOURCE_ARCHIVE_KIND'], 'github-tarball')
        self.assertEqual(environment['CONTABASE_COMMIT'], COMMIT)
        self.assertEqual(environment['CONTABASE_INTERNAL_PORT'], '18080')
        self.assertNotIn('CONTABASE_SETUP_TOKEN', environment)
        for tampered in (dict(identity, commit='e' * 40),
                         dict(identity, payload_sha256='a' * 64),
                         dict(identity, archive='branch-main')):
            with self.subTest(tampered=tampered), self.assertRaises(c.Rejected):
                e.invocation(self.chosen, 'source', t.Prepared(root, tampered, archive), network, directories, 'arm64')
        archive.write_bytes(b'tampered')
        with self.assertRaises(c.Rejected):
            e.invocation(self.chosen, 'source', t.Prepared(root, identity, archive), network, directories, 'arm64')

    def test_release_preserves_same_commit_helper_and_artifact_checksums(self):
        payload = b'synthetic binary artifact; never executable'
        checksums = (digest(payload) + '  contabase-linux-arm64.tar.gz\n').encode()
        proof = self.chosen['methods']['release']['arm64']
        proof.update(payload_sha256=digest(payload), checksums_sha256=digest(checksums))
        base = 'https://github.com/contabase-app/contabase/releases/download/' + VERSION + '/'
        raw = t.RAW + '/' + COMMIT + '/scripts/'
        helper_url = raw + 'install-contabase-release.sh'
        helper = b'#!/bin/bash\nprintf SHOULD_NEVER_EXECUTE\n'
        library = b'# synthetic adapter contract\n'
        wrapper = b'# synthetic update wrapper\n'
        self.net.release['assets'] = [{'name': name, 'browser_download_url': base + name}
                                      for name in ('checksums.txt', 'contabase-linux-arm64.tar.gz')]
        self.net.payloads.update({base + 'checksums.txt': checksums,
                                 base + 'contabase-linux-arm64.tar.gz': payload, helper_url: helper,
                                 raw + 'lib/contabase-bootstrap-adapter.sh': library,
                                 raw + 'lib/contabase-update-wrapper.sh': wrapper})
        prepared = t.prepare(self.net, self.net.manifest, self.chosen, 'release', 'arm64', self.root)
        self.assertEqual(prepared.identity['asset'], 'contabase-linux-arm64.tar.gz')
        self.assertEqual(prepared.identity['platform'], 'linux/arm64')
        self.assertEqual(prepared.identity['payload_sha256'], digest(payload))
        self.assertEqual(prepared.identity['checksums_sha256'], digest(checksums))
        self.assertEqual((prepared.root / 'install-contabase-release.sh').read_bytes(), helper)
        self.assertEqual((prepared.root / 'lib/contabase-bootstrap-adapter.sh').read_bytes(), library)
        self.assertEqual((prepared.root / 'lib/contabase-update-wrapper.sh').read_bytes(), wrapper)
        self.assertEqual((prepared.root / 'contabase-linux-arm64.tar.gz').read_bytes(), payload)

    def test_moved_tag_draft_wrong_release_date_or_type_blocks(self):
        for field, value in (('draft', True), ('prerelease', False), ('published_at', '2000-01-02T00:00:00Z'), ('tag_name', 'other')):
            original = self.net.release[field]; self.net.release[field] = value
            with self.subTest(field=field), self.assertRaises(c.Rejected):
                t.release_identity(self.net, self.net.manifest, self.chosen)
            self.net.release[field] = original
        with patch.object(self.net, 'document', side_effect=[self.net.release, {'sha': 'e' * 40}]), self.assertRaises(c.Rejected):
            t.release_identity(self.net, self.net.manifest, self.chosen)

    def test_corrupt_payload_rejected_before_helper_or_checkout(self):
        url = t.API + '/tarball/' + COMMIT
        self.net.payloads[url] = b'corrupt'
        with self.assertRaisesRegex(c.Rejected, 'SHA-256'):
            t.prepare(self.net, self.net.manifest, self.chosen, 'source', 'arm64', self.root, self.git)
        self.assertEqual(self.git_calls, [])

    def test_git_symlink_and_moved_fetch_commit_rejected_before_checkout(self):
        for stage in ('commit', 'tree'):
            calls = []
            def git(arguments, root):
                calls.append(arguments)
                if 'rev-parse' in arguments and stage == 'commit':
                    return b'eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee\n'
                if 'ls-tree' in arguments:
                    return b'120000 blob aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa\tlink\n'
                return self.git(arguments, root)
            with tempfile.TemporaryDirectory() as temporary, self.assertRaises(c.Rejected):
                t.checkout(self.chosen, Path(temporary), git)
            self.assertFalse(any('checkout' in arguments for arguments in calls))

    def test_archive_traversal_symlinks_and_mismatch_rejected_without_extraction(self):
        for name, kind in (('../escape', tarfile.REGTYPE), ('root/link', tarfile.SYMTYPE), ('root/VERSION', tarfile.REGTYPE)):
            stream = io.BytesIO()
            with tarfile.open(fileobj=stream, mode='w:gz') as archive:
                member = tarfile.TarInfo(name); member.type = kind; member.size = 3 if kind == tarfile.REGTYPE else 0
                member.linkname = '/etc/passwd' if kind == tarfile.SYMTYPE else ''
                archive.addfile(member, io.BytesIO(b'bad') if member.size else None)
            path = self.root / 'bad.tar.gz'; path.write_bytes(stream.getvalue())
            with self.subTest(name=name), self.assertRaises(c.Rejected):
                t.source_archive_matches(path, self.root)
        self.assertFalse((self.root.parent / 'escape').exists())


class EntryAndTransportTests(unittest.TestCase):
    def test_network_document_and_stream_limits_are_enforced(self):
        class Response(io.BytesIO):
            status = 200
            url = t.SITE + '/channels/beta.json'
            headers = {'Content-Length': '1024'}
        network = t.Network()
        with patch.object(network.opener, 'open', return_value=Response(b'not a manifest')):
            with self.assertRaises(c.Rejected):
                network.fetch(Response.url, limit=10)
        Response.headers = {}
        with patch.object(network.opener, 'open', return_value=Response(b'x' * 11)):
            with self.assertRaises(c.Rejected):
                network.fetch(Response.url, limit=10)

    def test_credentials_are_stripped_on_permitted_asset_redirect(self):
        request = urllib.request.Request('https://github.com/contabase-app/contabase/releases/download/' + VERSION + '/checksums.txt', headers={'Authorization': 'Bearer ' + SENTINEL})
        redirected = t.Redirects().redirect_request(request, None, 302, '', {}, 'https://release-assets.githubusercontent.com/asset?signature=synthetic')
        self.assertNotIn(SENTINEL, str(redirected.headers))

    def test_transport_rejects_arbitrary_origins_and_redirects(self):
        for url in ('http://get-contabase.pages.dev/channels/beta.json', 'https://evil.example/install.sh',
                    'https://raw.githubusercontent.com/evil/repo/main/install.sh',
                    'https://github.com/contabase-app/contabase/branches/main',
                    'https://get-contabase.pages.dev.evil.example/channels/beta.json',
                    'https://user:secret@get-contabase.pages.dev/channels/beta.json',
                    'https://contabase.pages.dev/channels/beta.json'):
            with self.subTest(url=url), self.assertRaises((c.Rejected, ValueError)):
                t.allowed(url)
        request = urllib.request.Request(t.SITE + '/channels/beta.json')
        with self.assertRaises(c.Rejected):
            t.Redirects().redirect_request(request, None, 302, '', {}, 'https://evil.example/file')

    def test_network_timeout_has_no_response_body_or_credentials_in_error(self):
        network = t.Network()
        with patch.object(network.opener, 'open', side_effect=OSError(SENTINEL)):
            with self.assertRaises(c.Rejected) as failure:
                network.fetch(t.SITE + '/channels/beta.json')
        self.assertNotIn(SENTINEL, str(failure.exception))

    def test_generated_wrappers_use_same_snapshot_and_different_channel(self):
        result = subprocess.run([sys.executable, '-B', str(ROOT / 'scripts/bootstrap/generate.py'), '--check'], capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr.decode())
        beta, stable = [(ROOT / 'public' / path).read_text() for path in ('beta/install.sh', 'install.sh')]
        self.assertEqual(beta.replace('--entry-channel beta', '--entry-channel stable'), stable)
        self.assertNotIn('--location', beta)
        self.assertNotIn('eval ', beta)

    def test_wrapper_failure_cleans_downloads_and_never_executes_corrupt_engine(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve(); tools = root / 'tools'; tools.mkdir()
            curl = tools / 'curl'
            curl.write_text('#!/usr/bin/env python3\nimport pathlib,sys\na=sys.argv\npathlib.Path(a[a.index("--output")+1]).write_text("corrupt")\nprint("200",end="")\n')
            curl.chmod(0o755)
            env = {'PATH': str(tools) + os.pathsep + os.environ['PATH'], 'TMPDIR': str(root)}
            result = subprocess.run(['bash', str(ROOT / 'public/beta/install.sh')], env=env, capture_output=True, timeout=10)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('divergente', result.stderr.decode())
            self.assertEqual(list(root.glob('contabase-entry.*')), [])

    def test_wrapper_without_tty_exits_promptly_after_verified_engine_download(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve(); tools = root / 'tools'; tools.mkdir()
            curl = tools / 'curl'
            curl.write_text('#!/usr/bin/env python3\nimport os,pathlib,sys,shutil\na=sys.argv\nname=a[-1].rsplit("/",1)[1]\nshutil.copyfile(pathlib.Path(os.environ["SYNTHETIC_ENGINE_ROOT"])/name,a[a.index("--output")+1])\nprint("200",end="")\n')
            curl.chmod(0o755)
            env = {'PATH': str(tools) + os.pathsep + os.environ['PATH'], 'TMPDIR': str(root),
                   'SYNTHETIC_ENGINE_ROOT': str(ROOT / 'public/bootstrap')}
            result = subprocess.run(['bash', str(ROOT / 'public/beta/install.sh')], env=env,
                                    stdin=subprocess.DEVNULL, capture_output=True, timeout=10)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('sem TTY', result.stderr.decode())
            self.assertEqual(list(root.glob('contabase-entry.*')), [])

    @unittest.skipUnless(os.environ.get('CONTABASE_BOOTSTRAP_LOCAL_PUBLIC_REPO'), 'optional read-only local public Git fixture')
    def test_real_complete_git_checkout_from_existing_local_public_tag(self):
        fixture = Path(os.environ['CONTABASE_BOOTSTRAP_LOCAL_PUBLIC_REPO']).resolve()
        version = 'v1.0.0-beta.7'
        commit = subprocess.check_output(['git', '-C', str(fixture), 'rev-parse', version + '^{commit}']).decode().strip()
        chosen = entry(version); chosen['commit'] = commit
        def offline_git(arguments, root):
            arguments = list(arguments)
            if 'fetch' in arguments:
                arguments[arguments.index('origin')] = str(fixture)
                arguments = ['-c', 'protocol.file.allow=always'] + arguments
            return t.run_git(arguments, root)
        with tempfile.TemporaryDirectory() as temporary:
            repository = t.checkout(chosen, Path(temporary).resolve(), offline_git)
            self.assertTrue((repository / '.git').is_dir())
            self.assertTrue((repository / 'scripts/lib').is_dir())
            self.assertTrue((repository / 'templates').is_dir())
            self.assertTrue((repository / 'assets').is_dir())
            self.assertEqual(subprocess.check_output(['git', '-C', str(repository), 'rev-parse', 'HEAD']).decode().strip(), commit)


if __name__ == '__main__':
    unittest.main()
