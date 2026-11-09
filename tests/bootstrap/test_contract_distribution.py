"""Distribution contract tests for the F3-C authenticated identity fields."""

from pathlib import Path
import sys
import unittest

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'public/bootstrap'))
import contract as c

VERSION = 'v1.0.0-beta.8'
COMMIT = 'a' * 40
UPDATER = 'b' * 64


def manifest(**changes):
    data = {'schema_version': 1, 'channel': 'beta', 'release_type': 'beta',
            'version': VERSION, 'published_at': '2026-11-08T12:00:00Z',
            'commit': COMMIT, 'updater_manifest_sha256': UPDATER,
            'display_name': 'Beta', 'next_display_name': 'Beta 9',
            'notes_url': 'https://github.com/contabase-app/contabase/releases/tag/' + VERSION}
    data.update(changes)
    return data


def legacy_manifest(version='v1.0.0-beta.7'):
    channel = c.channel_for(version)
    data = manifest(version=version, channel=channel, release_type=channel)
    del data['commit']
    del data['updater_manifest_sha256']
    return data


def entry(version=VERSION):
    proof = {'payload_sha256': 'c' * 64, 'evidence_id': 'synthetic-test'}
    return {'version': version, 'channel': c.channel_for(version), 'commit': COMMIT,
            'published_at': '2026-11-08T12:00:00Z', 'state': 'homologated',
            'methods': {'source': {'amd64': dict(proof)}},
            'updater_manifest_sha256': UPDATER}


class ManifestTests(unittest.TestCase):
    def test_beta_manifest_with_authenticated_identity_is_valid(self):
        data = manifest()
        self.assertIs(data, c.manifest(data))

    def test_legacy_beta_manifest_without_identity_remains_valid(self):
        legacy = legacy_manifest()
        self.assertIs(legacy, c.manifest(legacy))

    def test_beta8_requires_complete_identity(self):
        for missing in (('commit',), ('updater_manifest_sha256',), ('commit', 'updater_manifest_sha256')):
            with self.subTest(missing=missing):
                data = manifest()
                for key in missing:
                    del data[key]
                with self.assertRaises(c.Rejected):
                    c.manifest(data)

    def test_beta8_and_later_reject_invalid_identity(self):
        for changes in ({'commit': 'A' * 40}, {'commit': 'a' * 39},
                        {'updater_manifest_sha256': 'b' * 63},
                        {'updater_manifest_sha256': 'B' * 64},
                        {'updater_manifest_sha256': 1}):
            with self.subTest(changes=changes), self.assertRaises(c.Rejected):
                c.manifest(manifest(**changes))

    def test_identity_threshold_is_semantic_not_textual(self):
        for value in ('v1.0.0-beta.8', 'v1.0.0-beta.9', 'v1.0.0-beta.10',
                      'v1.0.0', 'v1.0.1-beta.1', 'v2.0.0-beta.1'):
            with self.subTest(value=value):
                data = legacy_manifest(value)
                with self.assertRaises(c.Rejected):
                    c.manifest(data)
        for value in ('v1.0.0-beta.7', 'v1.0.0-beta.6', 'v0.9.9', 'v0.9.9-beta.10'):
            with self.subTest(value=value):
                data = legacy_manifest(value)
                self.assertIs(data, c.manifest(data))

    def test_identity_fields_must_be_paired_and_hexadecimal(self):
        for changes in (
                {'commit': None},
                {'updater_manifest_sha256': None},
                {'commit': 'A' * 40},
                {'commit': 'a' * 39},
                {'updater_manifest_sha256': 'b' * 63},
                {'updater_manifest_sha256': 'B' * 64}):
            with self.subTest(changes=changes), self.assertRaises(c.Rejected):
                data = manifest()
                for key, value in changes.items():
                    if value is None:
                        del data[key]
                    else:
                        data[key] = value
                c.manifest(data)

    def test_stable_unpublished_rejects_updater_identity(self):
        stable = {'schema_version': 1, 'channel': 'stable', 'release_type': 'stable',
                  'version': None, 'published_at': None, 'display_name': 'Stable'}
        self.assertIs(stable, c.manifest(stable))
        for key, value in (('commit', COMMIT), ('updater_manifest_sha256', UPDATER)):
            with self.subTest(key=key), self.assertRaises(c.Rejected):
                c.manifest(dict(stable, **{key: value}))

    def test_cross_channel_and_decoy_versions_are_rejected(self):
        for value in ('v1.0.0', 'v1.0.0-beta.01', 'v1.0.0-rc.1', 'v01.0.0-beta.1'):
            with self.subTest(value=value), self.assertRaises(c.Rejected):
                c.manifest(manifest(version=value))


class CatalogTests(unittest.TestCase):
    def test_catalog_accepts_authenticated_entry(self):
        data = {'schema_version': 1, 'releases': [entry(), entry('v1.0.0-beta.7')]}
        self.assertIs(data, c.catalog(data))

    def test_catalog_accepts_legacy_entry_without_updater_identity(self):
        legacy = entry('v1.0.0-beta.6')
        del legacy['updater_manifest_sha256']
        data = {'schema_version': 1, 'releases': [legacy]}
        self.assertIs(data, c.catalog(data))

    def test_catalog_beta8_requires_updater_identity(self):
        data = entry()
        del data['updater_manifest_sha256']
        with self.assertRaises(c.Rejected):
            c.catalog({'schema_version': 1, 'releases': [data]})

    def test_catalog_mixed_legacy_and_beta8_entries(self):
        legacy = entry('v1.0.0-beta.7')
        del legacy['updater_manifest_sha256']
        accepted = {'schema_version': 1, 'releases': [legacy, entry()]}
        self.assertIs(accepted, c.catalog(accepted))
        invalid = entry()
        del invalid['updater_manifest_sha256']
        with self.assertRaises(c.Rejected):
            c.catalog({'schema_version': 1, 'releases': [legacy, invalid]})

    def test_catalog_rejects_bad_updater_identity_and_unknown_fields(self):
        for updater in ('b' * 63, 'B' * 64, 1, None):
            with self.subTest(updater=updater), self.assertRaises(c.Rejected):
                c.catalog({'schema_version': 1, 'releases': [dict(entry(), updater_manifest_sha256=updater)]})
        with self.assertRaises(c.Rejected):
            c.catalog({'schema_version': 1, 'releases': [dict(entry(), extra='x')]})

    def test_catalog_still_rejects_invalid_methods_and_architectures(self):
        cases = [
            {'source': {}},
            {'source': {'amd64': {}}},
            {'source': {'amd64': {'payload_sha256': 'c' * 64}}},
            {'source': {'riscv64': {'payload_sha256': 'c' * 64, 'evidence_id': 'x'}}},
            {'unknown': {'amd64': {'payload_sha256': 'c' * 64, 'evidence_id': 'x'}}},
            {'docker': {'amd64': {'payload_sha256': 'c' * 64, 'evidence_id': 'x'}}},
        ]
        for methods in cases:
            with self.subTest(methods=methods), self.assertRaises(c.Rejected):
                c.catalog({'schema_version': 1, 'releases': [dict(entry(), methods=methods)]})

    def test_available_selects_only_recommended_homologated_release(self):
        data = {'schema_version': 1, 'releases': [entry(), entry('v1.0.0-beta.7')]}
        result = c.available(manifest(), data, 'source', 'amd64')
        self.assertEqual(VERSION, result[0]['version'])
        with self.assertRaises(c.Rejected):
            c.available(manifest(version='v1.0.0-beta.7'), data, 'source', 'amd64')


if __name__ == '__main__':
    unittest.main()
