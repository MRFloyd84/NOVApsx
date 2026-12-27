#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
"""Reject firmware, games, saves and private assets in a public source tree.

This bounded content check is a release guard, not a legal provenance review or
secret scanner. Run it on the source directory before making a release archive.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

IGNORED = {'.git', '.venv', '__pycache__', '.pytest_cache'}
PRIVATE_DIRS = {'private', 'media', 'saves', 'states', 'backups', 'logs'}
FORBIDDEN_SUFFIXES = {'.bin', '.chd', '.cue', '.iso', '.img', '.pbp', '.m3u',
                      '.srm', '.mcd', '.mcr', '.sav', '.ldci', '.zip', '.mp3', '.mp4'}
# Synthetic test bytes are generated at test time and never stored in the tree.
FIRMWARE_SIZE = 512 * 1024


def check(root: Path) -> list[str]:
    problems=[]
    for directory, folders, files in os.walk(root, followlinks=False):
        base=Path(directory)
        for name in list(folders):
            if name in IGNORED:
                folders.remove(name)
            elif name in PRIVATE_DIRS:
                problems.append(f'Private/user-data directory: {(base/name).relative_to(root)}')
                folders.remove(name)
            elif (base/name).is_symlink():
                problems.append(f'Symlink: {(base/name).relative_to(root)}')
                folders.remove(name)
        for name in files:
            path=base/name;relative=path.relative_to(root)
            if path.is_symlink():problems.append(f'Symlink: {relative}');continue
            if path.suffix.lower() in FORBIDDEN_SUFFIXES or '.state' in path.name.lower():
                problems.append(f'Forbidden binary/media/user-data file: {relative}')
            if path.stat().st_size==FIRMWARE_SIZE:
                problems.append(f'Firmware-sized file requires review: {relative}')
    config=root/'config'/'novapsx.json'
    if config.exists():
        data=json.loads(config.read_text(encoding='utf-8'))
        if data.get('emulator',{}).get('install_bundled_bios'):
            problems.append('Public default must not stage bundled firmware')
    return problems


def main() -> int:
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root',type=Path,default=Path(__file__).resolve().parent.parent)
    args=parser.parse_args()
    if not args.root.is_dir():parser.error('Source directory does not exist')
    problems=check(args.root)
    if problems:
        for issue in problems:print(issue)
        return 1
    print('Public source check passed: no bundled firmware, images, saves or private media detected.')
    return 0


if __name__=='__main__':raise SystemExit(main())
