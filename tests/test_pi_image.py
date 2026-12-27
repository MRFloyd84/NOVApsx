# SPDX-License-Identifier: GPL-3.0-only
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('image_prepare',ROOT/'scripts/prepare-pi-image.py')
builder=importlib.util.module_from_spec(spec);spec.loader.exec_module(builder)


class PiImagePreparationTests(unittest.TestCase):
    def checkout(self, root):
        (root/'build-docker.sh').write_text('#!/bin/bash\n')
        (root/'stage2').mkdir()
        (root/'scripts').mkdir()
        (root/'scripts/common').write_text('ensure_next_loopdev() {\n  losetup -f\n}\nexport -f ensure_next_loopdev\n')

    def test_preparation_pins_source_and_contains_fresh_config_without_user_data(self):
        with tempfile.TemporaryDirectory() as raw:
            target=Path(raw);self.checkout(target)
            with patch.object(builder.subprocess,'check_output',return_value=builder.PI_GEN_COMMIT+'\n'):
                pack=target/'pack'; (pack/'media').mkdir(parents=True)
                import hashlib
                hashes={}
                for name in ('intro.mp4','novapsx_logo.png'):
                    data=('synthetic-'+name).encode();(pack/'media'/name).write_bytes(data);hashes[name]=hashlib.sha256(data).hexdigest()
                (pack/'sha256.json').write_text(json.dumps(hashes))
                config=builder.prepare(ROOT,target,pack)
                payload=target/'stage-novapsx/00-install/files/novapsx'
                self.assertFalse(json.loads((payload/'config/novapsx.json').read_text())['setup']['completed'])
                self.assertFalse((payload/'private').exists())
                self.assertEqual((payload/'media/intro.mp4').read_bytes(),b'synthetic-intro.mp4')
                self.assertIn('minor="${loopdev#/dev/loop}"',(target/'scripts/common').read_text())
                self.assertFalse((payload/'__pycache__').exists())
                self.assertEqual(config.stat().st_mode & 0o777,0o600)
                self.assertIn("ENABLE_SSH='0'",config.read_text())
                self.assertIn("PASSWORDLESS_SUDO='0'",config.read_text())
                manifest=json.loads((payload/'image/build-inputs.json').read_text())
                self.assertEqual(manifest['pi_gen_commit'],builder.PI_GEN_COMMIT)
                self.assertIn('novapsx/first_run.py',manifest['source_sha256'])
                with self.assertRaisesRegex(ValueError,'already exists'):builder.prepare(ROOT,target)

    def test_unreviewed_pi_gen_is_rejected_before_writing_output(self):
        with tempfile.TemporaryDirectory() as raw:
            target=Path(raw);self.checkout(target)
            with patch.object(builder.subprocess,'check_output',return_value='unreviewed\n'):
                with self.assertRaisesRegex(ValueError,'reviewed'):builder.prepare(ROOT,target)
            self.assertFalse((target/'config.novapsx').exists())
            self.assertFalse((target/'stage-novapsx').exists())

    def test_nested_checkout_rejected_to_prevent_recursive_source_copy(self):
        with self.assertRaisesRegex(ValueError,'non-nested'):builder.prepare(ROOT,ROOT/'pi-gen')

    def test_clean_image_includes_public_branding_without_private_pack(self):
        with tempfile.TemporaryDirectory() as raw:
            target=Path(raw);self.checkout(target)
            with patch.object(builder.subprocess,'check_output',return_value=builder.PI_GEN_COMMIT+'\n'):
                builder.prepare(ROOT,target)
            payload=target/'stage-novapsx/00-install/files/novapsx'
            for name in ('intro.mp4','novapsx_logo.png','game_intro.mp4','menu_music.mp3'):
                self.assertEqual((payload/'branding'/name).read_bytes(),(ROOT/'branding'/name).read_bytes())
            self.assertFalse((payload/'media/intro.mp4').exists())

    def test_corrupted_media_pack_is_rejected(self):
        with tempfile.TemporaryDirectory() as raw:
            pack=Path(raw);(pack/'media').mkdir()
            (pack/'sha256.json').write_text(json.dumps({'intro.mp4':'bad','novapsx_logo.png':'bad'}))
            (pack/'media/intro.mp4').write_bytes(b'wrong')
            with self.assertRaisesRegex(ValueError,'checksum mismatch'):builder.check_media(pack)

    def test_loop_fix_handles_annotations_and_full_minor_number(self):
        import subprocess
        with tempfile.TemporaryDirectory() as raw:
            target=Path(raw);self.checkout(target);builder.fix_loop_helper(target)
            script=(target/'scripts/common').read_text()
            # Simulate the missing-device branch even on CI runners where
            # /dev/loop0 already exists. Keep the actual parsed mknod args.
            self.assertIn('[[ -b "$loopdev" ]]', script)
            script=script.replace('[[ -b "$loopdev" ]]', '[[ -b "$MOCK_DEVICE_CHECK" ]]')
            for loop in ('/dev/loop0','/dev/loop0 (lost)','/dev/loop31 (lost)'):
                result=subprocess.run(['bash','-c','losetup() { printf "%s\\n" "$MOCK_LOOP"; }; mknod() { printf "%s\\n" "$@"; }; '+script+'\nensure_next_loopdev'],env={'MOCK_LOOP':loop,'MOCK_DEVICE_CHECK':str(target/'nonexistent-device')},text=True,capture_output=True,check=True)
                self.assertEqual(result.stdout.splitlines(),[loop.split()[0],'b','7',loop.split()[0].removeprefix('/dev/loop')])


class GameIntroImageTests(unittest.TestCase):
    def pack(self,root,names):
        import hashlib
        (root/'media').mkdir(parents=True)
        manifest={}
        for name in names:
            data=('synthetic-'+name).encode();(root/'media'/name).write_bytes(data)
            manifest[name]=hashlib.sha256(data).hexdigest()
        (root/'sha256.json').write_text(json.dumps(manifest))
        return root

    def test_optional_game_intro_keeps_boot_intro_and_logo(self):
        with tempfile.TemporaryDirectory() as raw:
            root=Path(raw);target=root/'pi-gen';target.mkdir();PiImagePreparationTests().checkout(target)
            boot=self.pack(root/'boot',('intro.mp4','novapsx_logo.png'))
            game=self.pack(root/'game',('game_intro.mp4',))
            with patch.object(builder.subprocess,'check_output',return_value=builder.PI_GEN_COMMIT+'\n'):
                builder.prepare(ROOT,target,boot,game)
            payload=target/'stage-novapsx/00-install/files/novapsx'
            for name in ('intro.mp4','novapsx_logo.png','game_intro.mp4'):
                self.assertEqual((payload/'media'/name).read_bytes(),('synthetic-'+name).encode())
            manifest=json.loads((payload/'image/build-inputs.json').read_text())
            self.assertIn('game_intro.mp4',manifest['media_sha256'])

    def test_corrupt_game_intro_pack_does_not_create_stage(self):
        with tempfile.TemporaryDirectory() as raw:
            root=Path(raw);target=root/'pi-gen';target.mkdir();PiImagePreparationTests().checkout(target)
            boot=self.pack(root/'boot',('intro.mp4','novapsx_logo.png'))
            game=self.pack(root/'game',('game_intro.mp4',));(game/'media/game_intro.mp4').write_bytes(b'corrupt')
            with patch.object(builder.subprocess,'check_output',return_value=builder.PI_GEN_COMMIT+'\n'):
                with self.assertRaisesRegex(ValueError,'checksum mismatch'):builder.prepare(ROOT,target,boot,game)
            self.assertFalse((target/'stage-novapsx').exists())
