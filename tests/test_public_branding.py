# SPDX-License-Identifier: GPL-3.0-only
import hashlib
import importlib.util
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from novapsx.public_branding import media_with_fallback, public_asset

ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('public_checker',ROOT/'scripts/check-public-source.py')
checker=importlib.util.module_from_spec(spec);spec.loader.exec_module(checker)


class PublicBrandingTests(unittest.TestCase):
    def test_assets_exist_and_match_reviewed_digests(self):
        self.assertEqual(len(checker.PUBLIC_BRANDING),4)
        for name,digest in checker.PUBLIC_BRANDING.items():
            self.assertEqual(hashlib.sha256((ROOT/name).read_bytes()).hexdigest(),digest)

    def test_guard_rejects_replaced_or_unapproved_media(self):
        with tempfile.TemporaryDirectory() as raw:
            root=Path(raw);(root/'branding').mkdir()
            (root/'branding/intro.mp4').write_bytes(b"not approved")
            (root/'branding/other.mp3').write_bytes(b"not approved")
            self.assertTrue(any("checksum mismatch" in e for e in checker.check(root)))
            self.assertTrue(any("other.mp3" in e for e in checker.check(root)))

    def test_default_media_fallback_and_private_precedence(self):
        with tempfile.TemporaryDirectory() as raw, patch.dict(os.environ,{},clear=True):
            root=Path(raw);(root/'media').mkdir();(root/'branding').mkdir()
            fallback=root/'branding/game_intro.mp4';fallback.touch()
            self.assertEqual(media_with_fallback("media/game_intro.mp4",root,"game_intro.mp4"),fallback)
            private=root/'media/game_intro.mp4';private.touch()
            self.assertEqual(media_with_fallback("media/game_intro.mp4",root,"game_intro.mp4"),private)
            self.assertEqual(media_with_fallback("/missing/custom.mp4",root,"game_intro.mp4"),Path("/missing/custom.mp4"))

    def test_ota_uses_stable_install_root_for_public_assets(self):
        with tempfile.TemporaryDirectory() as raw, patch.dict(os.environ,{"NOVAPSX_INSTALL_ROOT":raw},clear=True):
            root=Path(raw);(root/'branding').mkdir();(root/'branding/menu_music.mp3').touch()
            self.assertEqual(media_with_fallback("media/menu_music.mp3",root/'runtime',"menu_music.mp3"),root/'branding/menu_music.mp3')
            with self.assertRaises(ValueError):
                public_asset("../secrets",root)

    def test_boot_shell_uses_public_then_private(self):
        with tempfile.TemporaryDirectory() as raw:
            root=Path(raw)
            for name in ("scripts","bin","media","branding"):
                (root/name).mkdir()
            shutil.copyfile(ROOT/'scripts/start-novapsx.sh',root/'scripts/start-novapsx.sh')
            (root/'scripts/runtime-launch.py').write_text("pass\n")
            mpv=root/'bin/mpv';mpv.write_text('#!/bin/bash\nprintf "%s\\n" "${@: -1}"\n');mpv.chmod(0o755)
            (root/'branding/intro.mp4').touch()
            env={**os.environ,"PATH":str(root/'bin')+":"+os.environ["PATH"]}
            env.pop("NOVAPSX_INTRO",None)
            cmd=["bash",str(root/'scripts/start-novapsx.sh')]
            self.assertEqual(subprocess.check_output(cmd,env=env,text=True).strip(),str(root/'branding/intro.mp4'))
            (root/'media/intro.mp4').touch()
            self.assertEqual(subprocess.check_output(cmd,env=env,text=True).strip(),str(root/'media/intro.mp4'))
            self.assertEqual(subprocess.check_output(cmd,env={**env,"NOVAPSX_INTRO":str(root/'missing')},text=True).strip(),"")

    def test_logo_is_loadable(self):
        try:
            import pygame
        except ImportError:
            self.skipTest("pygame unavailable")
        logo=pygame.image.load(str(ROOT/'branding/novapsx_logo.png'))
        self.assertEqual(logo.get_size(),(512,512))
