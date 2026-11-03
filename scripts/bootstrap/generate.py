#!/usr/bin/env python3
"""Generate the two mutable entries from one template and engine snapshot."""

import argparse
import hashlib
from pathlib import Path


def generated(root):
    template = (root / 'scripts/bootstrap/entry.sh.in').read_text()
    downloads = '\n'.join('download ' + name + ' ' + hashlib.sha256(
        (root / 'public/bootstrap' / name).read_bytes()).hexdigest()
        for name in ('contract.py', 'transport.py', 'engine.py'))
    return {root / 'public' / entry: template.replace('@DOWNLOADS@', downloads).replace('@CHANNEL@', channel)
            for entry, channel in (('install.sh', 'stable'), ('beta/install.sh', 'beta'))}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true')
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[2]
    for path, content in generated(root).items():
        if args.check:
            if not path.exists() or path.read_text() != content:
                raise SystemExit('Wrapper differs: ' + str(path.relative_to(root)))
        else:
            path.write_text(content)
            path.chmod(0o755)


if __name__ == '__main__':
    main()
