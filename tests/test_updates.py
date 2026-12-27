# SPDX-License-Identifier: GPL-3.0-only
import hashlib, io, json, tempfile, unittest, zipfile, shutil, subprocess, sys
from pathlib import Path
from novapsx.updates import check_release, stage_archive, read_state, UpdateError, ASSET, local_versions, stage_local_rollback, write_state
from novapsx.update_ui import UpdateMixin

def release(version="0.21.24", draft=False, prerelease=False, assets=True):
    return json.dumps({"tag_name":"v"+version,"draft":draft,"prerelease":prerelease,"assets":[{"name":ASSET},{"name":ASSET+".sha256"}] if assets else []}).encode()

def bundle(version="0.21.24", extra=None):
    stream=io.BytesIO()
    files={"novapsx/__init__.py":f'__version__ = "{version}"\n',"novapsx/__main__.py":"pass","novapsx/ui.py":"pass","novapsx/updates.py":"pass","config/novapsx.json":"{}","novapsx/translations/en.json":"{}"}
    if extra: files.update(extra)
    with zipfile.ZipFile(stream,'w') as archive:
        for name,value in files.items(): archive.writestr(name,value)
    return stream.getvalue()

class UpdateTests(unittest.TestCase):
    def test_numeric_version_order(self):
        self.assertEqual(check_release("0.21.9",lambda *a:release()).version,"0.21.24")
        self.assertIsNone(check_release("0.21.24",lambda *a:release()))
    def test_no_prerelease(self):
        for kwargs in ({"draft":True},{"prerelease":True},{"assets":False}):
            with self.assertRaises(UpdateError):
                check_release("0.21.22",lambda *a:release(**kwargs))
    def test_stage_preserves_existing_data(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            (root/"media").mkdir()
            (root/"media/intro.mp4").write_bytes(b"personal")
            data=bundle()
            path=stage_archive(root,data,"0.21.24",hashlib.sha256(data).hexdigest())
            self.assertEqual((path/"media/intro.mp4").read_bytes(),b"personal")
            self.assertEqual(read_state(root),{"active":None,"pending":"0.21.24"})
    def test_bad_checksum_and_paths(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            data=bundle(extra={"../evil.py":"pass"})
            with self.assertRaises(UpdateError): stage_archive(root,data,"0.21.24","0"*64)
            with self.assertRaises(UpdateError): stage_archive(root,data,"0.21.24",hashlib.sha256(data).hexdigest())
            self.assertFalse((root/".updates/state.json").exists())
    def test_wrong_version(self):
        with tempfile.TemporaryDirectory() as d:
            data=bundle("0.21.99")
            with self.assertRaises(UpdateError): stage_archive(Path(d),data,"0.21.24",hashlib.sha256(data).hexdigest())
    def test_confirm_defaults_to_cancel(self):
        app=UpdateMixin()
        app._init_update()
        app.update_release=object()
        app.state="updates"
        app.update_selection=1
        app._update_confirm()
        self.assertEqual(app.state,"update_confirm")
        self.assertEqual(app.update_selection,1)
        app._update_confirm()
        self.assertEqual(app.state,"updates")
        self.assertFalse(app.update_busy)
    def test_menu_draws_both_languages_with_pygame(self):
        try:
            import pygame
        except ImportError:
            self.skipTest("pygame unavailable")
        from novapsx.ui import NovaPSXApp
        pygame.font.init()
        app = NovaPSXApp.__new__(NovaPSXApp)
        app.pg=pygame
        app.screen=pygame.Surface((960,720), pygame.SRCALPHA)
        app.config={"language":"de"}
        app._panel_cache={}
        app.font=pygame.font.Font(None,23)
        app.font_small=pygame.font.Font(None,17)
        app.font_title=pygame.font.Font(None,44)
        app._init_update()
        for language in ("de","en"):
            app.config["language"]=language
            for state in ("updates","update_confirm"):
                app.state=state
                app._draw_updates()
        pygame.font.quit()
    def test_local_rollback_stages_previous_without_overwriting_active(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            data=bundle("0.21.24")
            stage_archive(root,data,"0.21.24",hashlib.sha256(data).hexdigest())
            write_state(root,{"active":"0.22.0","pending":None})
            self.assertEqual(local_versions(root),("0.21.24",))
            stage_local_rollback(root,"0.22.0","0.21.24")
            self.assertEqual(read_state(root),{"active":"0.22.0","pending":"0.21.24"})
            with self.assertRaises(UpdateError):
                stage_local_rollback(root,"0.22.0","0.21.24")

    def test_retained_identical_release_can_be_reactivated(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d); data=bundle("0.22.0"); digest=hashlib.sha256(data).hexdigest()
            target=stage_archive(root,data,"0.22.0",digest)
            write_state(root,{"active":"0.21.24","pending":None})
            stage_archive(root,data,"0.22.0",digest)
            self.assertEqual(read_state(root)["pending"],"0.22.0")
            write_state(root,{"active":"0.21.24","pending":None})
            (target/"novapsx/ui.py").write_text("different")
            with self.assertRaises(UpdateError):
                stage_archive(root,data,"0.22.0",digest)
            self.assertIsNone(read_state(root)["pending"])

    def test_launcher_failed_pending_reverts(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d); scripts=root/'scripts'; scripts.mkdir()
            shutil.copyfile(Path(__file__).resolve().parents[1]/'scripts/runtime-launch.py',scripts/'runtime-launch.py')
            runtime=root/'.updates/releases/0.21.24/novapsx';runtime.mkdir(parents=True)
            (runtime/'__init__.py').write_text('')
            (runtime/'__main__.py').write_text('raise SystemExit(2)')
            state=root/'.updates/state.json'
            state.write_text(json.dumps({'active':None,'pending':'0.21.24'}))
            result=subprocess.run([sys.executable,str(scripts/'runtime-launch.py')],capture_output=True,timeout=8)
            self.assertEqual(result.returncode,1)
            self.assertEqual(json.loads(state.read_text()),{'active':None,'pending':None})
    def test_launcher_success_promotes(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d); scripts=root/'scripts'; scripts.mkdir()
            shutil.copyfile(Path(__file__).resolve().parents[1]/'scripts/runtime-launch.py',scripts/'runtime-launch.py')
            runtime=root/'.updates/releases/0.21.24/novapsx';runtime.mkdir(parents=True)
            (runtime/'__init__.py').write_text('')
            (runtime/'__main__.py').write_text('import os,time\nfrom pathlib import Path\n(Path(os.environ["NOVAPSX_INSTALL_ROOT"])/".updates"/("ready-"+os.environ["NOVAPSX_BOOT_TOKEN"])).write_text("ready")\ntime.sleep(.5)\n')
            state=root/'.updates/state.json';state.write_text(json.dumps({'active':None,'pending':'0.21.24'}))
            result=subprocess.run([sys.executable,str(scripts/'runtime-launch.py')],capture_output=True,timeout=8)
            self.assertEqual(result.returncode,0,result.stderr)
            self.assertEqual(json.loads(state.read_text()),{'active':'0.21.24','pending':None})
