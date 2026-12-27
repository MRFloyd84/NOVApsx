#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
"""Reject firmware, games, saves and private assets in a public source tree.

This bounded content check is a release guard, not a legal provenance review or
secret scanner. Run it on the source directory before making a release archive.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path

IGNORED = {'.git', '.venv', '__pycache__', '.pytest_cache'}
PRIVATE_DIRS = {'private', 'media', 'saves', 'states', 'backups', 'logs'}
FORBIDDEN_SUFFIXES = {'.bin', '.chd', '.cue', '.iso', '.img', '.pbp', '.m3u',
                      '.srm', '.mcd', '.mcr', '.sav', '.ldci', '.zip', '.mp3', '.mp4'}
PUBLIC_BRANDING = {'branding/intro.mp4': 'b8eb99579913f6f82febcb3a293cc3065474f53618490b39afde4df471211e52', 'branding/novapsx_logo.png': '677d118b94eaeb49d1497033e892e293e58a78c5c3fdfe1cfbb401129ea77a82', 'branding/game_intro.mp4': '3a3c1cffd6f2af158bd4088a5188f0d9835c9b62a63f023fae5a3a8e0c318320', 'branding/menu_music.mp3': '2956e07b56c0b2bb743d0d4239619e2eb0fb0a11d46f19720322b21599a6b104'}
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
            approved = PUBLIC_BRANDING.get(relative.as_posix())
            if approved is not None:
                if path.stat().st_size > 2 * 1024 * 1024 or hashlib.sha256(path.read_bytes()).hexdigest() != approved:
                    problems.append(f'Public branding checksum mismatch: {relative}')
                continue
            if relative.parts[0] == "branding" and path.suffix.lower() not in {".md", ".txt"}:
                problems.append(f'Unreviewed branding file: {relative}')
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
    print('Public source check passed: only reviewed public branding allowed; no firmware, saves or private media detected.')
    return 0


if __name__=='__main__':raise SystemExit(main())
