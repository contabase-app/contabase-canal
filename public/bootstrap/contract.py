"""Channel/catalog v1 validation. Pure functions; no I/O or installation."""

import copy
import datetime
import json
import re


class Rejected(ValueError):
    pass


def require(condition, message):
    if not condition:
        raise Rejected(message)


def load(text):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            require(key not in result, 'duplicate key')
            result[key] = value
        return result

    require(isinstance(text, str) and len(text.encode()) <= 1048576, 'document size')
    try:
        return json.loads(text, object_pairs_hook=unique,
                          parse_constant=lambda _: require(False, 'non JSON number'))
    except (ValueError, TypeError) as error:
        raise Rejected('invalid JSON') from error


def version(value):
    require(isinstance(value, str), 'version type')
    match = re.fullmatch(r'v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)(?:-beta\.(0|[1-9][0-9]*))?', value)
    require(match is not None and len(value) <= 128, 'public version')
    major, minor, patch, beta = match.groups()
    return (int(major), int(minor), int(patch), beta is None,
            int(beta) if beta is not None else 0)


def channel_for(value):
    version(value)
    return 'beta' if '-beta.' in value else 'stable'


AUTHENTICATED_FROM = version('v1.0.0-beta.8')


def requires_identity(value):
    return version(value) >= AUTHENTICATED_FROM


def timestamp(value):
    require(isinstance(value, str) and re.fullmatch(r'\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ', value), 'timestamp')
    try:
        datetime.datetime.strptime(value, '%Y-%m-%dT%H:%M:%SZ')
    except ValueError as error:
        raise Rejected('timestamp') from error


def digest(value, length=64):
    require(isinstance(value, str) and re.fullmatch('[0-9a-f]{%d}' % length, value), 'digest')


def manifest(data):
    require(isinstance(data, dict), 'manifest object')
    require(type(data.get('schema_version')) is int and data['schema_version'] == 1, 'schema')
    channel = data.get('channel')
    require(channel in ('beta', 'stable') and data.get('release_type') == channel, 'channel')
    require('version' in data and 'published_at' in data, 'manifest fields')
    identity = ('commit', 'updater_manifest_sha256')
    if data['version'] is None:
        require(channel == 'stable' and data['published_at'] is None, 'unavailable channel')
        require(not any(key in data for key in identity), 'unavailable channel identity')
    else:
        require(channel_for(data['version']) == channel, 'version outside channel')
        timestamp(data['published_at'])
        # Legacy manifests before Beta 8 may omit the authenticated updater
        # identity. Beta 8 and later require both fields, regardless of the
        # checkout's current VERSION.
        if requires_identity(data['version']):
            require(all(key in data for key in identity), 'updater identity required')
        require(any(key in data for key in identity) == all(key in data for key in identity),
                'updater identity fields')
        if 'commit' in data:
            digest(data['commit'], 40)
            digest(data['updater_manifest_sha256'])
    return data


def catalog(data):
    require(isinstance(data, dict) and set(data) == {'schema_version', 'releases'}, 'catalog fields')
    require(type(data['schema_version']) is int and data['schema_version'] == 1, 'schema')
    require(isinstance(data['releases'], list) and len(data['releases']) <= 1000, 'releases')
    seen = set()
    fields = {'version', 'channel', 'commit', 'published_at', 'state', 'methods'}
    for entry in data['releases']:
        require(isinstance(entry, dict) and set(entry) in (
            fields, fields | {'updater_manifest_sha256'}), 'entry fields')
        require(channel_for(entry['version']) == entry['channel'], 'entry channel')
        require(entry['version'] not in seen, 'duplicate version')
        seen.add(entry['version'])
        digest(entry['commit'], 40)
        timestamp(entry['published_at'])
        if requires_identity(entry['version']):
            require('updater_manifest_sha256' in entry, 'updater identity required')
        if 'updater_manifest_sha256' in entry:
            digest(entry['updater_manifest_sha256'])
        require(entry['state'] in ('published', 'homologated', 'withdrawn'), 'state')
        methods = entry['methods']
        require(isinstance(methods, dict) and bool(methods) and set(methods) <= {'docker', 'release', 'source'}, 'methods')
        for method, architectures in methods.items():
            require(isinstance(architectures, dict) and bool(architectures) and set(architectures) <= {'amd64', 'arm64'}, 'architectures')
            for proof in architectures.values():
                extra = {'docker': {'index_sha256'}, 'release': {'checksums_sha256'}, 'source': set()}[method]
                require(isinstance(proof, dict) and set(proof) == {'payload_sha256', 'evidence_id'} | extra, 'proof fields')
                require(isinstance(proof['evidence_id'], str) and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,127}', proof['evidence_id']), 'evidence')
                for key in set(proof) - {'evidence_id'}:
                    digest(proof[key])
    return data


def available(channel_manifest, release_catalog, method, arch, offset=0, limit=20):
    manifest(channel_manifest)
    catalog(release_catalog)
    require(method in ('docker', 'release', 'source') and arch in ('amd64', 'arm64'), 'target')
    require(type(offset) is int and offset >= 0 and type(limit) is int and 1 <= limit <= 100, 'pagination')
    require(channel_manifest['version'] is not None, 'stable unavailable')
    entries = [e for e in release_catalog['releases'] if e['channel'] == channel_manifest['channel'] and e['state'] == 'homologated']
    require(bool(entries), 'no homologation')
    entries.sort(key=lambda e: version(e['version']), reverse=True)
    require(entries[0]['version'] == channel_manifest['version'] and entries[0]['published_at'] == channel_manifest['published_at'], 'recommendation mismatch')
    return copy.deepcopy([e for e in entries if arch in e['methods'].get(method, {})][offset:offset + limit])


def select(channel_manifest, release_catalog, method, arch, verify, requested=None, existing=False):
    require(existing is False, 'existing installation requires explicit update')
    frozen_manifest, frozen_catalog = copy.deepcopy((channel_manifest, release_catalog))
    entries = available(frozen_manifest, frozen_catalog, method, arch, limit=100)
    # Listing pagination cannot limit manual selection to the first page.
    for offset in range(100, len(frozen_catalog['releases']), 100):
        entries += available(frozen_manifest, frozen_catalog, method, arch, offset, 100)
    target = requested if requested is not None else frozen_manifest['version']
    require(channel_for(target) == frozen_manifest['channel'], 'requested channel')
    chosen = next((e for e in entries if e['version'] == target), None)
    require(chosen is not None, 'target unavailable')
    try:
        verified = verify(copy.deepcopy(chosen), method, arch)
    except Exception as error:
        raise Rejected('verification unavailable; no fallback') from error
    require(verified is True, 'tag/release/payload verification failed')
    return chosen
