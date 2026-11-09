"""Synthetic tests for the release/channel candidate generator."""

import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from unittest.mock import patch
import unittest

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'public/bootstrap'))
import contract as c

SPEC = importlib.util.spec_from_file_location(
    'generate_release', ROOT / 'scripts/channels/generate_release.py')
g = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(g)

VERSION = 'v1.0.0-beta.8'
COMMIT = 'a' * 40
PUBLISHED = '2026-11-08T12:00:00Z'


def evidence(state='homologated'):
    return {'state': state, 'methods': {
        'docker': {'amd64': {'payload_sha256': '1' * 64, 'index_sha256': '2' * 64,
                             'evidence_id': 'synthetic-docker-amd64'}},
        'release': {'amd64': {'payload_sha256': '3' * 64, 'checksums_sha256': '4' * 64,
                              'evidence_id': 'synthetic-release-amd64'}},
        'source': {'amd64': {'payload_sha256': '5' * 64,
                             'evidence_id': 'synthetic-source-amd64'}}}}


def source_tree(root):
    for relative in g.BUNDLE_PATHS:
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = VERSION + '\n' if relative == 'VERSION' else 'synthetic ' + relative + '\n'
        path.write_text(payload, encoding='utf-8')


def manifest_base():
    return {'schema_version': 1, 'channel': 'beta', 'release_type': 'beta',
            'display_name': 'Beta', 'next_display_name': 'Beta 8',
            'version': 'v1.0.0-beta.7', 'published_at': '2026-11-01T23:09:58Z',
            'notes_url': 'https://github.com/contabase-app/contabase/releases/tag/v1.0.0-beta.7'}


def catalog_base():
    return {'schema_version': 1, 'releases': [
        {'version': 'v1.0.0-beta.7', 'channel': 'beta', 'commit': 'b' * 40,
         'published_at': '2026-11-01T23:09:58Z', 'state': 'homologated',
         'methods': {'source': {'amd64': {'payload_sha256': '6' * 64,
                                           'evidence_id': 'synthetic-beta7'}}},
         'updater_manifest_sha256': '7' * 64}]}


class GeneratorTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix='contabase-release-generator-')
        self.addCleanup(self.temporary.cleanup)
        self.base = Path(self.temporary.name).resolve()
        self.source = self.base / 'source'
        source_tree(self.source)
        self.output = self.base / 'candidate'
        self.evidence_path = self.base / 'evidence.json'
        self.evidence_path.write_text(json.dumps(evidence()), encoding='utf-8')
        self.manifest_path = self.base / 'beta-base.json'
        self.manifest_path.write_text(json.dumps(manifest_base()), encoding='utf-8')
        self.catalog_path = self.base / 'releases-base.json'
        self.catalog_path.write_text(json.dumps(catalog_base()), encoding='utf-8')

    def cli_args(self, output=None, **changes):
        values = {
            '--source-root': str(self.source), '--version': VERSION, '--commit': COMMIT,
            '--published-at': PUBLISHED, '--evidence': str(self.evidence_path),
            '--output': str(output or self.output),
            '--catalog-base': str(self.catalog_path),
            '--manifest-base': str(self.manifest_path),
            '--next-display-name': 'Beta 9',
        }
        values.update(changes)
        result = []
        for key, value in values.items():
            if value is None:
                continue
            result += [key] if value == '' else [key, value]
        return result

    def run_generator(self, output=None, **changes):
        return g.generate(g.arguments(self.cli_args(output, **changes)))

    def read(self, name):
        return (self.output / name).read_bytes()

    def test_generates_deterministic_f3c_files(self):
        result = self.run_generator()
        first = {name: self.read(name) for name in result['files']}
        self.run_generator()
        self.assertEqual(first, {name: self.read(name) for name in result['files']})

        updater = first['updater.sha256']
        self.assertNotIn(b'\r', updater)
        lines = updater.decode('ascii').splitlines()
        self.assertEqual('commit=' + COMMIT, lines[0])
        expected = []
        for relative in sorted(g.BUNDLE_PATHS):
            expected.append(g.sha256((self.source / relative).read_bytes()) + '  ' + relative)
        self.assertEqual(expected, lines[1:])

        catalog = json.loads(first['releases-v1.json'])
        manifest = json.loads(first['beta.json'])
        self.assertIs(catalog, c.catalog(catalog))
        self.assertIs(manifest, c.manifest(manifest))
        self.assertEqual([VERSION, 'v1.0.0-beta.7'],
                         [item['version'] for item in catalog['releases']])
        entry = catalog['releases'][0]
        self.assertEqual(set(entry), {'version', 'channel', 'commit', 'published_at', 'state',
                                      'methods', 'updater_manifest_sha256'})
        self.assertEqual(COMMIT, entry['commit'])
        self.assertEqual(PUBLISHED, entry['published_at'])
        self.assertEqual(g.sha256(updater), entry['updater_manifest_sha256'])
        self.assertEqual(g.sha256(updater), manifest['updater_manifest_sha256'])
        self.assertEqual(COMMIT, manifest['commit'])
        self.assertEqual('Beta', manifest['display_name'])
        self.assertEqual('Beta 9', manifest['next_display_name'])
        self.assertEqual(g.RELEASE_URL + VERSION, manifest['notes_url'])
        self.assertIsNotNone(c.available(manifest, catalog, 'source', 'amd64'))

    def test_tampered_bundle_changes_manifest_identity(self):
        first = self.run_generator()
        original = self.read('updater.sha256')
        target = self.source / 'scripts/lib/contabase-update-wrapper.sh'
        target.write_text('tampered\n', encoding='utf-8')
        second = self.run_generator()
        changed = self.read('updater.sha256')
        self.assertNotEqual(original, changed)
        self.assertNotEqual(first['updater_manifest_sha256'], second['updater_manifest_sha256'])
        first_lines = original.decode('ascii').splitlines()[1:]
        expected_path = 'scripts/lib/contabase-update-wrapper.sh'
        old_hash = next(line.split('  ')[0] for line in first_lines if line.endswith(expected_path))
        self.assertNotEqual(old_hash, g.sha256(target.read_bytes()))

    def test_version_and_git_commit_divergence_are_rejected(self):
        (self.source / 'VERSION').write_text('v1.0.0-beta.7\n', encoding='utf-8')
        with self.assertRaisesRegex(c.Rejected, 'VERSION'):
            self.run_generator()

        (self.source / 'VERSION').write_text(VERSION + '\n', encoding='utf-8')
        (self.source / '.git').mkdir()
        try:
            with patch.object(g, 'git', return_value=subprocess.CompletedProcess(
                    [], 0, ('b' * 40 + '\n').encode(), b'')), self.assertRaisesRegex(c.Rejected, 'commit'):
                self.run_generator()
            with patch.object(g, 'git', side_effect=[
                    subprocess.CompletedProcess([], 0, (COMMIT + '\n').encode(), b''),
                    subprocess.CompletedProcess([], 1, b'', b'')]), self.assertRaisesRegex(c.Rejected, 'difere'):
                self.run_generator()
        finally:
            (self.source / '.git').rmdir()

    def test_evidence_rejects_missing_fields_unknown_methods_and_architectures(self):
        cases = [
            {'state': 'homologated'},
            {'state': 'unknown', 'methods': evidence()['methods']},
            dict(evidence(), extra=True),
            {'state': 'homologated', 'methods': {}},
        ]
        for payload in cases:
            with self.subTest(payload=payload):
                self.evidence_path.write_text(json.dumps(payload), encoding='utf-8')
                with self.assertRaises(c.Rejected):
                    self.run_generator()
        for methods in (
                {'docker': {'amd64': {'payload_sha256': '1' * 64, 'evidence_id': 'x'}}},
                {'source': {'riscv64': {'payload_sha256': '1' * 64, 'evidence_id': 'x'}}},
                {'unknown': {'amd64': {'payload_sha256': '1' * 64, 'evidence_id': 'x'}}}):
            with self.subTest(methods=methods):
                self.evidence_path.write_text(json.dumps(
                    {'state': 'homologated', 'methods': methods}), encoding='utf-8')
                with self.assertRaises(c.Rejected):
                    self.run_generator()

    def test_published_only_release_is_generated_without_fabricated_homologation(self):
        self.evidence_path.write_text(json.dumps(evidence('published')), encoding='utf-8')
        self.run_generator()
        catalog = json.loads(self.read('releases-v1.json'))
        self.assertEqual('published', catalog['releases'][0]['state'])
        with self.assertRaises(c.Rejected):
            c.available(json.loads(self.read('beta.json')), catalog, 'source', 'amd64')

    def test_idempotent_regeneration_rejects_changed_commit(self):
        self.run_generator()
        base = json.loads(self.read('releases-v1.json'))
        base['releases'][0]['commit'] = 'c' * 40
        self.catalog_path.write_text(json.dumps(base), encoding='utf-8')
        with self.assertRaisesRegex(c.Rejected, 'materializada'):
            self.run_generator()

    def test_unpublished_stable_keeps_version_null(self):
        stable = {'schema_version': 1, 'channel': 'stable', 'release_type': 'stable',
                  'display_name': 'Stable', 'next_display_name': None, 'version': None,
                  'published_at': None, 'message': 'Nenhuma release stable publicada ainda.'}
        path = self.base / 'stable-base.json'
        path.write_text(json.dumps(stable), encoding='utf-8')
        output = self.base / 'stable-candidate'
        result = g.generate(g.arguments(self.cli_args(str(output), **{
            '--source-root': None, '--version': None, '--commit': None, '--published-at': None,
            '--evidence': None, '--catalog-base': None, '--manifest-base': str(path),
            '--next-display-name': None, '--unpublished': ''})))
        self.assertEqual(['stable.json'], result['files'])
        manifest = json.loads((output / 'stable.json').read_bytes())
        self.assertIs(manifest, c.manifest(manifest))
        self.assertIsNone(manifest['version'])
        self.assertIsNone(manifest['published_at'])
        self.assertEqual('Nenhuma release stable publicada ainda.', manifest['message'])
        self.assertNotIn('commit', manifest)
        self.assertFalse((output / 'updater.sha256').exists())
        with self.assertRaises(c.Rejected):
            g.generate(g.arguments(self.cli_args(str(self.base / 'bad-stable'), **{
                '--source-root': None, '--version': None, '--commit': None,
                '--published-at': None, '--evidence': None, '--catalog-base': None,
                '--manifest-base': str(path), '--next-display-name': None,
                '--unpublished': '', '--channel': 'beta'})))

    def test_stable_published_generation_keeps_beta_entries_independent(self):
        (self.source / 'VERSION').write_text('v1.0.0\n', encoding='utf-8')
        stable = {'schema_version': 1, 'channel': 'stable', 'release_type': 'stable',
                  'display_name': 'Stable', 'next_display_name': None, 'version': None,
                  'published_at': None, 'message': 'Nenhuma release stable publicada ainda.'}
        path = self.base / 'stable-base.json'
        path.write_text(json.dumps(stable), encoding='utf-8')
        self.run_generator(**{
            '--version': 'v1.0.0', '--manifest-base': str(path),
            '--next-display-name': None})
        manifest = json.loads(self.read('stable.json'))
        catalog = json.loads(self.read('releases-v1.json'))
        self.assertIs(manifest, c.manifest(manifest))
        self.assertEqual('stable', manifest['channel'])
        self.assertEqual('v1.0.0', manifest['version'])
        self.assertEqual(['v1.0.0', 'v1.0.0-beta.7'],
                         [item['version'] for item in catalog['releases']])
        self.assertEqual('v1.0.0-beta.7', catalog['releases'][1]['version'])
        self.assertIsNotNone(c.available(manifest, catalog, 'source', 'amd64'))

    def test_output_must_stay_outside_public_and_source(self):
        with self.assertRaisesRegex(c.Rejected, 'public/'):
            self.run_generator(output=ROOT / 'public' / 'should-not-exist')
        self.assertFalse((ROOT / 'public' / 'should-not-exist').exists())
        with self.assertRaisesRegex(c.Rejected, 'origem'):
            self.run_generator(output=self.source / 'candidate')
        self.assertFalse((self.source / 'candidate').exists())


if __name__ == '__main__':
    unittest.main()
