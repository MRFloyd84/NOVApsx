#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
"""Prepare a clean pi-gen stage; never flashes drives or runs a privileged build."""
from __future__ import annotations
import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import secrets
import shutil
import subprocess

PI_GEN_COMMIT = 'd346cd53562b3c6b4f94c9155175f814258c456d'
STAGE_NAME = 'stage-novapsx'
EXCLUDED = {'.git', '.venv', '__pycache__', '.pytest_cache'}



def check_media(pack: Path) -> dict[str, str]:
    manifest=json.loads((pack/'sha256.json').read_text())
    if set(manifest) != {'intro.mp4','novapsx_logo.png'}:
        raise ValueError('Expected NovaPSX intro and menu logo media pack')
    for name,expected in manifest.items():
        file=pack/'media'/name
        if file.is_symlink() or hashlib.sha256(file.read_bytes()).hexdigest()!=expected:
            raise ValueError('Media pack checksum mismatch: '+name)
    return manifest


def check_game_intro(pack: Path) -> dict[str, str]:
    manifest = json.loads((pack/'sha256.json').read_text())
    if set(manifest) != {'game_intro.mp4'}:
        raise ValueError('Expected separate game_intro.mp4 media pack')
    file = pack/'media/game_intro.mp4'
    if file.is_symlink() or hashlib.sha256(file.read_bytes()).hexdigest() != manifest['game_intro.mp4']:
        raise ValueError('Game intro checksum mismatch')
    return manifest


def fix_loop_helper(pi_gen: Path) -> None:
    path=pi_gen/'scripts/common'
    text=path.read_text()
    start=text.index('ensure_next_loopdev() {')
    end=text.index('\nexport -f ensure_next_loopdev',start)
    fixed='ensure_next_loopdev() {\n    local loopdev minor\n    loopdev="$(losetup -f)" || return 1\n    loopdev="${loopdev%% *}"\n    [[ "$loopdev" =~ ^/dev/loop[0-9]+$ ]] || return 1\n    minor="${loopdev#/dev/loop}"\n    [[ -b "$loopdev" ]] || mknod "$loopdev" b 7 "$minor"\n}'
    backup=path.with_name('common.before-loopfix')
    if not backup.exists():backup.write_text(text)
    path.write_text(text[:start]+fixed+text[end:])

def prepare(project: Path, pi_gen: Path, media_pack: Path | None = None, game_intro_pack: Path | None = None) -> Path:
    project=project.resolve(); pi_gen=pi_gen.resolve()
    if project == pi_gen or project in pi_gen.parents or pi_gen in project.parents:
        raise ValueError('pi-gen and NovaPSX must be separate, non-nested directories')
    if not (pi_gen/'build-docker.sh').is_file():
        raise ValueError('Expected an existing pi-gen checkout')
    revision=subprocess.check_output(['git','-C',str(pi_gen),'rev-parse','HEAD'],text=True).strip()
    if revision != PI_GEN_COMMIT:
        raise ValueError(f'Use the reviewed pi-gen revision {PI_GEN_COMMIT}; found {revision}')
    stage=pi_gen/STAGE_NAME; config=pi_gen/'config.novapsx'
    if stage.exists() or config.exists():
        raise ValueError('Preparation output already exists; use a fresh checkout or review it first')
    spec=importlib.util.spec_from_file_location('release_check',project/'scripts/check-public-source.py')
    checker=importlib.util.module_from_spec(spec);spec.loader.exec_module(checker)
    problems=checker.check(project)
    if problems:raise ValueError('Public-source check failed: '+ '; '.join(problems))
    if media_pack is None:
        missing = [name for name in checker.PUBLIC_BRANDING if not (project/name).is_file()]
        if missing:
            raise ValueError('Bundled public branding incomplete: ' + ', '.join(missing))
        media_manifest = {}
    else:
        media_manifest=check_media(media_pack.resolve())
    game_intro_manifest = check_game_intro(game_intro_pack.resolve()) if game_intro_pack else {}
    # Reviewed upstream helper needs normalized loop names in Docker on CachyOS.
    fix_loop_helper(pi_gen)
    paths=sorted(p for p in project.rglob('*') if p.is_file() and not any(part in EXCLUDED for part in p.relative_to(project).parts))
    inputs={str(p.relative_to(project)):hashlib.sha256(p.read_bytes()).hexdigest() for p in paths}
    # Preparation never reads HOME, /dev/input, a mounted SSD or an installed console.
    try:
        shutil.copytree(project/'image'/STAGE_NAME,stage)
        payload=stage/'00-install/files/novapsx';payload.mkdir(parents=True)
        for path in paths:
            dest=payload/path.relative_to(project);dest.parent.mkdir(parents=True,exist_ok=True)
            shutil.copy2(path,dest)
        (payload/'media').mkdir()
        for name in media_manifest:
            shutil.copy2(media_pack/'media'/name,payload/'media'/name)
        if game_intro_pack:
            shutil.copy2(game_intro_pack/'media/game_intro.mp4',payload/'media/game_intro.mp4')
        media_manifest = {**media_manifest, **game_intro_manifest}
        (payload/'image/build-inputs.json').write_text(json.dumps({'pi_gen_commit':revision,'source_sha256':inputs,'media_sha256':media_manifest,'core_download':'installer nightly; record hash and obtain matching source before redistribution'},indent=2)+'\n')
        # pi-gen requires an initial password when bypassing its keyboard-based
        # account wizard. The final stage irreversibly replaces it with '!'.
        temporary_password=secrets.token_hex(32)
        config.write_text("\n".join([
            "IMG_NAME='NovaPSX-v0.22.2'", "RELEASE='trixie'", "ARCH='arm64'",
            "DEPLOY_COMPRESSION='xz'", "TARGET_HOSTNAME='novapsx'",
            "STAGE_LIST='stage0 stage1 stage2 stage-novapsx'",
            "FIRST_USER_NAME='nova-admin'", f"FIRST_USER_PASS='{temporary_password}'",
            "DISABLE_FIRST_BOOT_USER_RENAME='1'", "PASSWORDLESS_SUDO='0'",
            "ENABLE_SSH='0'", "ENABLE_CLOUD_INIT='0'", "LOCALE_DEFAULT='en_GB.UTF-8'",
        ])+'\n')
        config.chmod(0o600)
        (pi_gen/'stage2/SKIP_IMAGES').touch()
    except Exception:
        shutil.rmtree(stage,ignore_errors=True)
        config.unlink(missing_ok=True)
        raise
    return config


def main() -> int:
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--pi-gen',required=True,type=Path)
    parser.add_argument('--media-pack',type=Path,help='Optional verified private intro/logo pack; otherwise use bundled public branding')
    parser.add_argument('--game-intro-pack',type=Path,help='Optional separate verified game-start intro pack')
    args=parser.parse_args()
    try:config=prepare(Path(__file__).resolve().parent.parent,args.pi_gen,args.media_pack,args.game_intro_pack)
    except (OSError,ValueError,subprocess.CalledProcessError) as exc:
        parser.exit(1,f'Image preparation failed: {exc}\n')
    print(f'Prepared: {config}')
    print('No IMG built or boot-tested. See docs/PI_IMAGE.md for build and release gates.')
    return 0


if __name__=='__main__':raise SystemExit(main())
