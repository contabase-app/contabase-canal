"""Synthetic dispatch contract; these tests do not grant public admission."""
from contextlib import redirect_stdout, redirect_stderr
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import test_bootstrap as fixtures

c, e, t = fixtures.c, fixtures.e, fixtures.t


class DispatchTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix='contabase-dispatch-test-')
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name).resolve()
        self.checkout = self.root / 'checkout'
        (self.checkout / 'scripts').mkdir(parents=True)
        self.helper = self.checkout / 'scripts/install-contabase-docker.sh'
        self.install = self.root / 'installed'
        self.chosen = fixtures.entry()
        proof = self.chosen['methods']['docker']['arm64']
        self.identity = {'version': fixtures.VERSION, 'channel': 'beta',
                         'index_digest': 'sha256:' + proof['index_sha256'],
                         'platform_digest': 'sha256:' + proof['payload_sha256'],
                         'platform': 'linux/arm64'}
        self.network = e.NetworkConfig('local', 18080, 'http://localhost:18080',
                                       'localhost,127.0.0.1,::1', '', 'local-docker', '127.0.0.1', 8080)
        self.paths = e.Paths(self.install, self.install / 'data', self.install)

    def command(self, script='exit 0\n'):
        self.helper.write_text('#!/bin/bash\nset -eu\n' + script)
        return e.invocation(self.chosen, 'docker', t.Prepared(self.checkout, self.identity),
                            self.network, self.paths, 'arm64')

    def run_command(self, command):
        output = io.StringIO()
        with redirect_stdout(output), redirect_stderr(output):
            e.dispatch(command, 'docker')
        return output.getvalue()

    def test_docker_executes_exact_argv_cwd_and_restricted_environment(self):
        command = self.command('''python3 - <<'CHILD'
import json, os
from pathlib import Path
Path('child.json').write_text(json.dumps({'cwd': os.getcwd(), 'env': dict(os.environ)}))
print('SYNTHETIC-SECRET-IN-CHILD-OUTPUT')
CHILD
''')
        with patch.dict(os.environ, {'AUTH_ENCRYPTION_KEY': fixtures.SENTINEL,
                                     'BASH_ENV': '/nonexistent', 'DOCKER_HOST': 'tcp://evil:2375',
                                     'PYTHONPATH': '/nonexistent', 'GITHUB_TOKEN': fixtures.SENTINEL}):
            output = self.run_command(command)
        result = json.loads((self.checkout / 'child.json').read_text())
        self.assertEqual(result['cwd'], str(self.checkout))
        for name in ('AUTH_ENCRYPTION_KEY', 'SECURITY_MASTER_KEY', 'CONTABASE_SETUP_TOKEN',
                     'BASH_ENV', 'SHELLOPTS', 'DOCKER_HOST', 'DOCKER_CONFIG', 'GITHUB_TOKEN', 'PYTHONPATH'):
            self.assertNotIn(name, result['env'])
        self.assertNotIn(fixtures.SENTINEL, output)
        self.assertNotIn('SYNTHETIC-SECRET-IN-CHILD-OUTPUT', output)
        self.assertEqual(result['env']['CONTABASE_INSTALL_MODE'], 'image')
        self.assertFalse(Path(result['env']['HOME']).exists())
        self.assertIn('http://localhost:18080/setup', output)
        self.assertIn('docker-compose.image.yml', output)
        self.assertNotIn('--build', output)

    def test_docker_post_setup_guidance_requires_administrative_privileges(self):
        output = self.run_command(self.command())
        self.assertIn('remova o token do arquivo usando sudo', output)
        self.assertIn('  cd ' + str(self.install), output)
        self.assertIn('  sudo docker compose -f docker-compose.image.yml up -d --force-recreate', output)
        self.assertIn('(0600)', output)
        self.assertNotIn('--build', output)
        self.assertNotRegex(output, r'(?m)^\s+docker compose')
        self.assertNotIn(fixtures.SENTINEL, output)

    def test_invocation_rejects_unadmitted_method_or_platform(self):
        self.command()
        for chosen in (dict(self.chosen, state='published'), dict(self.chosen, methods={'release': {}})):
            with self.subTest(state=chosen['state']), self.assertRaisesRegex(c.Rejected, 'admissão'):
                e.invocation(chosen, 'docker', t.Prepared(self.checkout, self.identity),
                              self.network, self.paths, 'arm64')

    def test_release_executes_verified_helper_through_shared_executor(self):
        artifact = self.checkout / 'contabase-linux-arm64.tar.gz'
        artifact.write_bytes(b'synthetic artifact')
        checksums = self.checkout / 'checksums.txt'
        checksums.write_text('synthetic checksums')
        (self.checkout / 'lib').mkdir()
        for name in ('contabase-bootstrap-adapter.sh', 'contabase-update-wrapper.sh'):
            (self.checkout / 'lib' / name).write_text('# synthetic library\n')
        (self.checkout / 'install-contabase-release.sh').write_text('#!/bin/bash\nexit 0\n')
        identity = {'version': fixtures.VERSION, 'channel': 'beta', 'asset': artifact.name,
                    'platform': 'linux/arm64', 'payload_sha256': e.digest_file(artifact),
                    'checksums_sha256': e.digest_file(checksums)}
        directories = e.Paths(self.root / 'bundle', self.root / 'data', self.root / 'config')
        command = e.invocation(self.chosen, 'release', t.Prepared(self.checkout, identity),
                               self.network, directories, 'arm64')
        # Release passed its independent gate; it now dispatches directly.
        # Source remains blocked by METHOD_BLOCKS with no bypass flag.
        with redirect_stdout(io.StringIO()) as output:
            e.dispatch(command, 'release')
        self.assertIn('systemctl restart contabase', output.getvalue())
        self.assertIn(str(directories.config / 'contabase.env'), output.getvalue())
        with patch.dict(os.environ, {'CONTABASE_FORCE': '1'}), self.assertRaisesRegex(c.Rejected, 'Source Bootstrap bloqueado'):
            e.dispatch(command, 'source')

    def test_process_options_disallow_shell_and_interactive_input(self):
        command = self.command()
        with patch.object(subprocess, 'Popen') as popen:
            popen.return_value.wait.return_value = 0
            self.run_command(command)
        args, kwargs = popen.call_args
        self.assertEqual(args[0], command.argv)
        self.assertEqual(kwargs['cwd'], self.checkout)
        self.assertIs(kwargs['shell'], False)
        self.assertIs(kwargs['start_new_session'], True)
        for name in ('stdin', 'stdout', 'stderr'):
            self.assertEqual(kwargs[name], subprocess.DEVNULL)

    def test_release_source_unknown_and_generic_force_environment_cannot_activate(self):
        command = self.command()
        with patch.dict(os.environ, {'CONTABASE_FORCE': '1', 'CONTABASE_ALLOW_UNHOMOLOGATED': '1'}), patch.object(subprocess, 'Popen') as popen:
            for method in ('release', 'source', 'unknown'):
                with self.subTest(method=method), self.assertRaises(c.Rejected):
                    e.dispatch(command, method)
        popen.assert_not_called()

    def test_installer_failure_preserves_created_files_without_success(self):
        for reason in ('nonzero-installer-status',):
            command = self.command('mkdir -p "$CONTABASE_INSTALL_DIR"\nprintf retained > "$CONTABASE_INSTALL_DIR/retained"\nprintf secret >&2\nexit 1\n')
            output = io.StringIO()
            with self.subTest(reason=reason), redirect_stdout(output), self.assertRaisesRegex(c.Rejected, 'healthcheck'):
                e.dispatch(command, 'docker')
            self.assertEqual((self.install / 'retained').read_text(), 'retained')
            self.assertNotIn('Instalação concluída', output.getvalue())
            self.assertNotIn('secret', output.getvalue().replace('secrets', ''))

    def test_helper_changed_or_wrong_argv_never_executes(self):
        command = self.command()
        self.helper.write_text('exit 0 # changed\n')
        with patch.object(subprocess, 'Popen') as popen, self.assertRaises(c.Rejected):
            self.run_command(command)
        popen.assert_not_called()
        command = self.command()
        with self.assertRaises(c.Rejected):
            self.run_command(e.Invocation(('bash', '-c', 'echo unsafe'), command.cwd, command.environment))

    def test_cancel_terminates_process_group_and_waits_before_temp_cleanup(self):
        command = self.command()
        with patch.object(subprocess, 'Popen') as popen, patch.object(os, 'killpg') as kill:
            process = popen.return_value
            process.pid = 12345
            process.wait.side_effect = [e.Cancelled(), 0]
            process.poll.return_value = None
            with self.assertRaises(e.Cancelled):
                self.run_command(command)
            kill.assert_called_once_with(12345, e.signal.SIGTERM)
            self.assertEqual(process.wait.call_count, 2)
        self.assertFalse(Path(popen.call_args.kwargs['env']['HOME']).exists())


class AdmissionBoundaryTests(unittest.TestCase):
    setUp = fixtures.WizardTests.setUp
    flags = fixtures.WizardTests.flags
    execute = fixtures.WizardTests.execute

    def test_admitted_docker_reaches_real_child_after_three_read_only_checks(self):
        roots = []
        def prepare(_net, _manifest, chosen, _method, _arch, root):
            roots.append(root)
            (root / 'scripts').mkdir()
            (root / 'scripts/install-contabase-docker.sh').write_text(
                '#!/bin/bash\nmkdir "$CONTABASE_INSTALL_DIR"\nprintf retained > "$CONTABASE_INSTALL_DIR/marker"\n')
            proof = chosen['methods']['docker']['arm64']
            return t.Prepared(root, {'version': chosen['version'], 'channel': chosen['channel'],
                                    'index_digest': 'sha256:' + proof['index_sha256'],
                                    'platform_digest': 'sha256:' + proof['payload_sha256'],
                                    'platform': 'linux/arm64'})
        with patch.object(t, 'prepare', side_effect=prepare):
            result, output = self.execute(self.flags('docker'))
        self.assertEqual(result, 0)
        self.assertEqual(self.probe.inspections, 3)
        self.assertEqual((self.root / 'bundle/marker').read_text(), 'retained')
        self.assertFalse(roots[0].exists())
        self.assertIn('Primeiro acesso:', output)

    def test_docker_rechecks_existing_state_after_payload_verification(self):
        def prepare(_net, _manifest, _chosen, _method, _arch, root):
            self.probe.occupied = True
            return t.Prepared(root, None)
        with patch.object(t, 'prepare', side_effect=prepare), patch.object(e, 'invocation'), patch.object(e, 'dispatch') as dispatch:
            with self.assertRaisesRegex(c.Rejected, 'existente'):
                self.execute(self.flags('docker'))
        dispatch.assert_not_called()

    def test_source_blocks_before_payload_download(self):
        with patch.object(t, 'prepare') as prepare:
            with self.assertRaisesRegex(c.Rejected, 'Bootstrap bloqueado'):
                self.execute(self.flags('source'))
            prepare.assert_not_called()

    def test_release_admitted_reaches_dispatch_after_three_read_only_checks(self):
        def prepare(_net, _manifest, _chosen, _method, _arch, root):
            artifact = b'synthetic artifact'
            payload_sha = hashlib.sha256(artifact).hexdigest()
            checksums = (payload_sha + '  contabase-linux-arm64.tar.gz\n').encode()
            (root / 'contabase-linux-arm64.tar.gz').write_bytes(artifact)
            (root / 'checksums.txt').write_bytes(checksums)
            (root / 'lib').mkdir()
            (root / 'lib/contabase-bootstrap-adapter.sh').write_text('# synthetic\n')
            (root / 'lib/contabase-update-wrapper.sh').write_text('# synthetic\n')
            (root / 'install-contabase-release.sh').write_text('#!/bin/bash\nexit 0\n')
            return t.Prepared(root, {'version': fixtures.VERSION, 'channel': 'beta',
                                     'asset': 'contabase-linux-arm64.tar.gz', 'platform': 'linux/arm64',
                                     'payload_sha256': e.digest_file(root / 'contabase-linux-arm64.tar.gz'),
                                     'checksums_sha256': e.digest_file(root / 'checksums.txt')})
        with patch.object(t, 'prepare', side_effect=prepare), patch.object(e, 'dispatch') as dispatch:
            result, output = self.execute(self.flags('release'))
        self.assertEqual(result, 0)
        dispatch.assert_called_once()
        self.assertEqual(dispatch.call_args[0][1], 'release')

    def test_published_only_catalog_never_reaches_dispatch(self):
        self.net.catalog['releases'][0]['state'] = 'published'
        with patch.object(e, 'dispatch') as dispatch, self.assertRaises(c.Rejected):
            self.execute(self.flags('docker'))
        dispatch.assert_not_called()
