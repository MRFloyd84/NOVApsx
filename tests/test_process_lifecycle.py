# SPDX-License-Identifier: GPL-3.0-only
import os
import signal
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from novapsx.launcher import (_process_group_active, _terminate_process_group,
                             _launch_lock, launch_game, LaunchError, EmulatorSpec)


class ProcessLifecycleTests(unittest.TestCase):
    def test_proc_parser_handles_spaces_parentheses_and_zombies(self):
        with tempfile.TemporaryDirectory() as raw:
            root=Path(raw);directory=root/'123';directory.mkdir()
            (directory/'stat').write_text('123 (name ) with spaces) S 1 77 77 0')
            self.assertTrue(_process_group_active(77,root))
            self.assertFalse(_process_group_active(78,root))
            (directory/'stat').write_text('123 (name) Z 1 77 77 0')
            self.assertFalse(_process_group_active(77,root))

    def test_exited_wrapper_does_not_skip_child_cleanup(self):
        process=Mock(pid=987654);process.poll.return_value=0
        with patch('novapsx.launcher._process_group_active',side_effect=[True,False,False]),patch('novapsx.launcher.os.killpg') as kill:
            self.assertTrue(_terminate_process_group(process))
        kill.assert_called_once_with(process.pid,signal.SIGTERM)

    def test_force_kill_is_followed_by_wait(self):
        process=Mock(pid=987654);process.poll.return_value=None
        process.wait.side_effect=[subprocess.TimeoutExpired('test',3),-9]
        with patch('novapsx.launcher._process_group_active',return_value=False),patch('novapsx.launcher.os.killpg') as kill:
            self.assertTrue(_terminate_process_group(process))
        self.assertEqual([call.args[1] for call in kill.call_args_list],[signal.SIGTERM,signal.SIGKILL])
        self.assertEqual(process.wait.call_count,2)

    def test_own_group_is_never_signalled(self):
        process=Mock(pid=os.getpgrp())
        with patch('novapsx.launcher.os.killpg') as kill:
            self.assertFalse(_terminate_process_group(process))
        kill.assert_not_called()

    def test_busy_lock_prevents_preparation_and_is_reusable(self):
        with tempfile.TemporaryDirectory() as raw:
            root=Path(raw)
            with _launch_lock(root):
                with patch('novapsx.launcher._launch_game_locked') as launch:
                    with self.assertRaisesRegex(LaunchError,'läuft bereits'):
                        launch_game(EmulatorSpec('custom',None,None,('/bin/true',)),{'data_root':str(root)},root/'game.chd')
                    launch.assert_not_called()
            with _launch_lock(root):pass

    def test_lock_is_released_after_exception(self):
        with tempfile.TemporaryDirectory() as raw:
            root=Path(raw)
            with self.assertRaises(ValueError):
                with _launch_lock(root):raise ValueError('failure')
            with _launch_lock(root):pass

    def test_lock_symlink_is_rejected(self):
        with tempfile.TemporaryDirectory() as raw:
            root=Path(raw);outside=root/'outside';outside.write_text('retain')
            (root/'.emulator-session.lock').symlink_to(outside)
            with self.assertRaises(OSError):
                with _launch_lock(root):pass
            self.assertEqual(outside.read_text(),'retain')

    def test_cleanup_failure_is_not_reported_as_success(self):
        with tempfile.TemporaryDirectory() as raw:
            root=Path(raw);game=root/'game.chd';game.write_bytes(b'MComprHD');telemetry={}
            with patch('novapsx.launcher._terminate_process_group',return_value=False):
                with self.assertRaisesRegex(LaunchError,'nicht vollständig'):
                    launch_game(EmulatorSpec('custom',None,None,('/bin/true','{game}')),{'data_root':str(root/'data')},game,telemetry=telemetry)
            self.assertFalse(telemetry['emulator_group_cleaned'])

    def test_cleanup_exception_preserves_original_monitoring_failure(self):
        with tempfile.TemporaryDirectory() as raw:
            root=Path(raw);game=root/'game.chd';game.write_bytes(b'MComprHD')
            process=Mock(pid=987654);process.wait.side_effect=ValueError('monitor failure')
            with patch('novapsx.launcher.subprocess.Popen',return_value=process),patch('novapsx.launcher._terminate_process_group',side_effect=OSError('cleanup failure')),patch('novapsx.launcher.logging.getLogger'):
                with self.assertRaisesRegex(ValueError,'monitor failure'):
                    launch_game(EmulatorSpec('custom',None,None,('/bin/true','{game}')),{'data_root':str(root/'data')},game)

    def test_lock_is_released_when_owning_process_is_killed(self):
        with tempfile.TemporaryDirectory() as raw:
            root=Path(raw);ready=root/'ready'
            script="from pathlib import Path;import time;from novapsx.launcher import _launch_lock;\nwith _launch_lock(Path("+repr(str(root))+")):\n Path("+repr(str(ready))+").touch();time.sleep(30)"
            process=subprocess.Popen([sys.executable,'-c',script])
            try:
                import time
                deadline=time.monotonic()+5
                while not ready.exists():
                    self.assertIsNone(process.poll())
                    self.assertLess(time.monotonic(),deadline)
                    time.sleep(0.01)
                with self.assertRaises(LaunchError):
                    with _launch_lock(root):pass
                process.kill();process.wait(timeout=2)
                with _launch_lock(root):pass
            finally:
                if process.poll() is None:process.kill();process.wait(timeout=2)

    def test_real_wrapper_child_and_sigterm_ignoring_processes_are_cleaned(self):
        # Isolate PR_SET_CHILD_SUBREAPER in a separate test harness. No process-
        # wide adoption policy is enabled in NovaPSX itself.
        harness=r'''
import ctypes,os,subprocess,sys,tempfile,time
from pathlib import Path
from novapsx.launcher import launch_game,EmulatorSpec,_process_group_active,_terminate_process_group
assert ctypes.CDLL(None).prctl(36,1,0,0,0)==0
with tempfile.TemporaryDirectory() as raw:
 root=Path(raw);pidfile=root/'child.pid';game=root/'game.chd';game.write_bytes(b'MComprHD')
 wrapper=root/'wrapper.py'
 wrapper.write_text("import os,sys,time\\nfrom pathlib import Path\\nchild=os.fork()\\nif child==0:\\n Path(sys.argv[1]).write_text(str(os.getpid()))\\n time.sleep(30)\\nelse:\\n while not Path(sys.argv[1]).exists():time.sleep(0.01)\\n")
 wrapper.write_text(wrapper.read_text().replace('\\n','\n'))
 telemetry={}
 code=launch_game(EmulatorSpec('custom',None,None,(sys.executable,str(wrapper),str(pidfile),'{game}')),{'data_root':str(root/'data')},game,telemetry=telemetry)
 assert code==0 and telemetry['emulator_group_cleaned'] is True
 child=int(pidfile.read_text());pid,status=os.waitpid(child,0);assert pid==child and os.WIFSIGNALED(status)
 ready=root/'ready'
 program="import signal,time;from pathlib import Path;signal.signal(signal.SIGTERM,signal.SIG_IGN);Path("+repr(str(ready))+").touch();time.sleep(30)"
 process=subprocess.Popen([sys.executable,'-c',program],start_new_session=True)
 try:
  deadline=time.monotonic()+5
  while not ready.exists():
   assert time.monotonic()<deadline
   time.sleep(0.01)
  assert _terminate_process_group(process)
  assert process.returncode==-9 and not _process_group_active(process.pid)
 finally:
  if process.poll() is None:process.kill();process.wait()
print('real wrapper/child cleanup and SIGKILL/reap: OK')
'''
        completed=subprocess.run([sys.executable,'-c',harness],capture_output=True,text=True,timeout=15)
        self.assertEqual(completed.returncode,0,completed.stderr)
        self.assertIn('OK',completed.stdout)
