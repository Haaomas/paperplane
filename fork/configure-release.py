#!/usr/bin/env python3
"""Prepare fork-only publication manifests; never generate or store a private key."""
import argparse
import json
from pathlib import Path
import re
import sys
import tempfile
import os

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'tools'))
import make_update

BASE = 'https://github.com/Haaomas/paperplane/releases/'


def records(stock_release, stock_keys, version, pub):
    if not re.fullmatch(r'(0|[1-9][0-9]{0,2})\.(0|[1-9][0-9]{0,2})\.(0|[1-9][0-9]{0,2})', version):
        raise ValueError('version must be MAJOR.MINOR.PATCH')
    def seq(v):
        a, b, c = map(int, v.split('.'))
        return a * 1000000 + b * 1000 + c
    if seq(version) < 1000 or seq(version) <= seq(stock_release['version']):
        raise ValueError('fork version must be newer than the checkout release')
    if not re.fullmatch(r'[0-9a-f]{64}', pub) or make_update._decompress(bytes.fromhex(pub)) is None:
        raise ValueError('not an Ed25519 public key')
    fork_entries = [k for k in stock_keys['keys'] if k['name'] == 'haaomas-fork']
    if fork_entries and (len(fork_entries) != 1 or fork_entries[0]['public'] != pub):
        raise ValueError('key rotation must be planned separately')
    if any(k['public'] == pub and k['name'] != 'haaomas-fork' for k in stock_keys['keys']):
        raise ValueError('do not reuse an upstream key')
    release = {'format': 2, 'version': version,
               'update_stable': BASE + 'latest/download/paperplane.index',
               'update_beta': BASE + 'download/fork-beta/paperplane.index',
               'update_files': BASE + 'download/'}
    keys = {'format': 1, 'comment': 'Fork release key only; private key is held outside Git.',
            'keys': [{'name': 'haaomas-fork', 'role': 'release', 'public': pub}]}
    return release, keys


def write(path, data):
    with tempfile.NamedTemporaryFile(mode='w', dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
        try:
            json.dump(data, f, indent=2)
            f.write('\n'); f.flush(); os.fsync(f.fileno())
            os.chmod(tmp, 0o644)
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--public-key', type=Path, required=True)
    p.add_argument('--version', required=True)
    p.add_argument('--apply', action='store_true', help='write the two checked-in manifest files')
    a = p.parse_args()
    if a.public_key.suffix != '.pub':
        p.error('supply only the .pub public key, NEVER the .key seed')
    release = ROOT / 'manifest/release.json'
    keys = ROOT / 'manifest/update-keys.json'
    try:
        new_release, new_keys = records(json.loads(release.read_text()), json.loads(keys.read_text()), a.version, a.public_key.read_text().strip())
        if a.apply:
            # Both records validated before either write; inspect/commit both together.
            # The build must not run while these two files are being changed.
            write(release, new_release)
            write(keys, new_keys)
        print(json.dumps({'applied': a.apply, 'release': new_release, 'update_keys': new_keys}, indent=2))
    except (OSError, ValueError, KeyError) as e:
        p.error(str(e))


if __name__ == '__main__':
    main()
