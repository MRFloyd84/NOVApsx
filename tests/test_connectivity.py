# SPDX-License-Identifier: GPL-3.0-only
import importlib.machinery
import importlib.util
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch
from novapsx.connectivity import ConnectivityManager
from novapsx.first_run import PAGES
from novapsx.system_setup_ui import TEXT_KEYS, COUNTRIES
from novapsx.ui import NovaPSXApp

ROOT=Path(__file__).resolve().parents[1]


def helper(name):
    loader=importlib.machinery.SourceFileLoader(name,str(ROOT/'system'/name))
    spec=importlib.util.spec_from_loader(name,loader)
    module=importlib.util.module_from_spec(spec);loader.exec_module(module)
    return module


class ConnectivityTests(unittest.TestCase):
    def setUp(self):self.h=helper('novapsx-connectivity')

    def test_password_is_only_in_stdin_not_command_arguments(self):
        with patch('novapsx.connectivity.subprocess.run',return_value=subprocess.CompletedProcess([],0,'{}','')) as run:
            ConnectivityManager().request('ssh-enable',password='my Secret!123')
        self.assertNotIn('my Secret!123',str(run.call_args.args))
        self.assertEqual(json.loads(run.call_args.kwargs['input'])['password'],'my Secret!123')
        self.assertNotIn('shell',run.call_args.kwargs)

    def test_raw_subprocess_errors_are_not_displayed(self):
        with patch('novapsx.connectivity.subprocess.run',return_value=subprocess.CompletedProcess([],1,'SECRET','SECRET')):
            with self.assertRaisesRegex(RuntimeError,'Systemeinrichtung fehlgeschlagen'):
                ConnectivityManager().request('ssh-enable',password='SECRET')

    def test_timeouts_are_reported_without_secret(self):
        with patch('novapsx.connectivity.subprocess.run',side_effect=subprocess.TimeoutExpired(['SECRET'],100)):
            with self.assertRaisesRegex(RuntimeError,'nicht erreichbar'):
                ConnectivityManager().request('status')

    def test_wifi_scan_unescapes_colons_and_backslashes_and_deduplicates(self):
        output=r'Home\:Wifi:60:WPA2'+'\n'+r'Home\:Wifi:90:WPA2'+'\n'+r'Back\\slash:50:WPA2'+'\n'
        with patch.object(self.h,'run',return_value=Mock(stdout=output)):
            nets=self.h.scan()
        self.assertEqual(nets[0]['ssid'],'Home:Wifi');self.assertEqual(nets[0]['signal'],90)
        self.assertEqual(nets[1]['ssid'],'Back\\slash')

    def test_enterprise_and_wpa3_only_not_claimed_supported(self):
        with patch.object(self.h,'run',return_value=Mock(stdout='Corp:90:WPA2 802.1X\nModern:80:WPA3\nOpen:70:--\n')):
            nets=self.h.scan()
        self.assertEqual([n['supported'] for n in nets],[False,False,True])

    def test_ssid_and_password_cannot_inject_keyfile_sections(self):
        for ssid,password in [('ssid\n[evil]','12345678'),('ssid','12345678\n[evil]')]:
            with self.assertRaises(RuntimeError):self.h.profile_text(ssid,password,'uuid')

    def test_unicode_ssid_limit_is_bytes_not_characters(self):
        with self.assertRaises(RuntimeError):self.h.profile_text('ä'*20,'12345678','uuid')

    def test_profile_escapes_spaces_and_backslashes(self):
        value=self.h.profile_text(' My\\WiFi ',' abc\\defg ','uuid')
        self.assertIn(r'ssid=\sMy\\WiFi\s',value)
        self.assertIn(r'psk=\sabc\\defg\s',value)

    def test_invalid_country_rejected_before_running_command(self):
        with patch.object(self.h,'run') as run:
            with self.assertRaises(RuntimeError):self.h.country('DE; reboot')
            run.assert_not_called()

    def test_invalid_ssh_password_rejected_before_mutation(self):
        with patch.object(self.h,'run') as run:
            for password in ('short','abcdefghijk\nboom',None):
                with self.assertRaises(RuntimeError):self.h.ssh_enable(password)
            run.assert_not_called()

    def test_atomic_profile_is_owner_only(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'wifi';self.h.atomic_write(path,'secret')
            self.assertEqual(path.stat().st_mode & 0o777,0o600)
            self.assertEqual(path.read_text(),'secret')
            self.assertEqual(len(list(Path(d).iterdir())),1)

    def test_failed_wifi_only_removes_its_new_profile(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);old=root/'keep.nmconnection';old.write_text('existing')
            def run(command,**kwargs):
                if 'up' in command:raise RuntimeError('failure')
                return Mock(stdout='',returncode=0)
            with patch.object(self.h,'PROFILES',root),patch.object(self.h,'country'),patch.object(self.h,'scan',return_value=[{'ssid':'Home','supported':True,'security':'WPA2'}]),patch.object(self.h,'run',side_effect=run):
                with self.assertRaisesRegex(RuntimeError,'WLAN-Verbindung'):
                    self.h.wifi_connect({'ssid':'Home','password':'12345678','country':'DE'})
            self.assertEqual(old.read_text(),'existing');self.assertEqual(list(root.iterdir()),[old])

    def test_ssh_enable_validates_config_before_start_and_uses_stdin(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'ssh.conf';calls=[]
            def run(command,**kwargs):
                calls.append((command,kwargs));return Mock(stdout='passwordauthentication yes\n',returncode=0)
            with patch.object(self.h,'SSH_CONFIG',path),patch.object(self.h,'run',side_effect=run),patch.object(self.h.pwd,'getpwnam',return_value=Mock()),patch.object(self.h,'status',return_value={'ssh':True}):
                self.assertTrue(self.h.ssh_enable('secretPassword1')['ssh'])
            commands=[x[0] for x in calls]
            self.assertLess(commands.index(['/usr/sbin/sshd','-t']),commands.index(['systemctl','enable','--now','ssh.service']))
            self.assertEqual(next(k['input_text'] for c,k in calls if c==['chpasswd']),'nova-admin:secretPassword1\n')
            self.assertNotIn('secretPassword1',str(commands))

    def test_invalid_ssh_config_restores_previous_file_and_does_not_enable(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'ssh.conf';path.write_text('original')
            def run(command,**kwargs):
                if command==['/usr/sbin/sshd','-t']:raise RuntimeError('bad config')
                return Mock(stdout='',returncode=0)
            with patch.object(self.h,'SSH_CONFIG',path),patch.object(self.h,'run',side_effect=run) as runner,patch.object(self.h.pwd,'getpwnam',return_value=Mock()):
                with self.assertRaises(RuntimeError):self.h.ssh_enable('secretPassword1')
            self.assertEqual(path.read_text(),'original')
            self.assertFalse(any('enable' in call.args[0] for call in runner.call_args_list))

    def test_country_persists_kernel_hint_without_shell(self):
        with patch.object(self.h,'run') as run,patch.object(self.h,'atomic_write') as write:
            self.h.country('DE')
        self.assertEqual(run.call_args_list[0].args[0],['iw','reg','set','DE'])
        self.assertIn('ieee80211_regdom=DE',write.call_args.args[1])

    def test_wpa2_wpa3_transition_can_use_wpa2_personal(self):
        with patch.object(self.h,'run',return_value=Mock(stdout='Home:90:WPA2 WPA3\n')):
            self.assertTrue(self.h.scan()[0]['supported'])

    def test_disabling_ssh_also_blocks_socket_reactivation(self):
        import io
        with tempfile.TemporaryDirectory() as directory:
            real_open=open
            def locked_open(path,mode):return real_open(Path(directory)/'lock',mode)
            with patch('builtins.open',side_effect=locked_open),patch.object(self.h.sys,'stdin',io.StringIO('{}')),patch.object(self.h,'run',return_value=Mock()) as run,patch.object(self.h,'status',return_value={'ssh':False}),patch('builtins.print'):
                self.h.main(['ssh-disable'])
        commands=[call.args[0] for call in run.call_args_list]
        self.assertIn(['systemctl','disable','--now','ssh.socket'],commands)
        self.assertIn(['systemctl','mask','ssh.socket'],commands)
        self.assertIn(['systemctl','disable','--now','ssh.service'],commands)


class ConnectivityUITests(unittest.TestCase):
    def app(self):
        app=NovaPSXApp.__new__(NovaPSXApp);app._init_connectivity()
        app.setup_active=True;app.state='setup';app.config={'emulator':{'playstation_layout':{'start_button':7}}}
        app.error='';app.status='';app._system_request=Mock();return app

    def test_wizard_exposes_all_three_connections(self):
        self.assertTrue({'wifi','ssh','bluetooth'}.issubset({p.action for p in PAGES}))

    def test_wifi_requires_explicit_country_selection(self):
        app=self.app();app._open_connectivity('wifi')
        self.assertEqual(app.state,'wifi_country');app._system_request.assert_not_called()
        app._system_confirm();app._system_request.assert_called_once_with('wifi-country',country=COUNTRIES[0])

    def test_password_confirmation_mismatch_does_not_enable_ssh(self):
        app=self.app();app.state='ssh';app._ssh_first('passwordLong1');app._ssh_second('passwordLong2')
        app._system_request.assert_not_called();self.assertEqual(app.ssh_password,'')

    def test_confirmed_password_passed_without_changing_profiles(self):
        app=self.app();before=json.dumps(app.config);app.state='ssh';app._ssh_first('passwordLong1');app._ssh_second('passwordLong1')
        app._system_request.assert_called_once_with('ssh-enable',password='passwordLong1')
        self.assertEqual(json.dumps(app.config),before);self.assertEqual(app.ssh_password,'')

    def test_cancel_clears_both_secret_fields(self):
        app=self.app();app.state='ssh';app._ssh_first('passwordLong1');app.text_value='partial';app._back()
        self.assertEqual(app.state,'ssh');self.assertEqual(app.text_value,'');self.assertEqual(app.ssh_password,'')
        self.assertIsNone(app.text_callback)

    def test_keyboard_grid_can_enter_and_submit_using_controller(self):
        app=self.app();callback=Mock();app._open_setup_text('WLAN-PASSWORT',callback,64)
        app.text_cursor=TEXT_KEYS.index('A');app._confirm();app.text_cursor=TEXT_KEYS.index('!');app._confirm()
        app.text_cursor=TEXT_KEYS.index('OK');app._confirm()
        callback.assert_called_once_with('A!');self.assertEqual(app.text_value,'')

    def test_busy_action_cannot_be_abandoned_or_duplicated(self):
        app=self.app();app.state='ssh';app.connectivity_busy=True;app._back();app._confirm()
        self.assertEqual(app.state,'ssh');app._system_request.assert_not_called()

    def test_system_response_committed_on_ui_thread(self):
        app=self.app();app.state='wifi_country';app.connectivity_busy=True
        app.connectivity_results.put((True,{'networks':[]},'wifi-country'));app._apply_connectivity_results()
        self.assertFalse(app.connectivity_busy);self.assertTrue(app.wifi_country_set);self.assertEqual(app.state,'wifi')

    def test_failed_action_leaves_page_retryable(self):
        app=self.app();app.state='wifi';app.connectivity_busy=True
        app.connectivity_results.put((False,'failure','wifi-connect'));app._apply_connectivity_results()
        self.assertFalse(app.connectivity_busy);self.assertEqual(app.state,'wifi');self.assertEqual(app.error,'failure')

    def test_bluetooth_returns_to_wizard_after_pairing(self):
        app=self.app();app.state='bluetooth';app.bluetooth_busy=False;app.bluetooth_return_state='setup'
        app._back();self.assertEqual(app.state,'setup')


class BluetoothPairTests(unittest.TestCase):
    def test_pair_waits_then_trusts_and_checks_connection(self):
        h=helper('novapsx-bluetooth')
        with patch.object(h,'run',return_value=Mock()) as run,patch.object(h,'device_info',side_effect=[{'Paired':'yes','Connected':'no'},{'Paired':'yes','Connected':'yes'}]):
            h.pair('AA:BB:CC:DD:EE:FF')
        commands=[call.args[0] for call in run.call_args_list]
        self.assertEqual(commands[0],['bluetoothctl','--agent','NoInputNoOutput','--timeout','30','pair','AA:BB:CC:DD:EE:FF'])
        self.assertEqual(commands[1][1],'trust');self.assertEqual(commands[2][1],'connect')

    def test_paired_but_disconnected_is_not_reported_as_success(self):
        h=helper('novapsx-bluetooth')
        with patch.object(h,'run',return_value=Mock()),patch.object(h,'device_info',return_value={'Paired':'yes','Connected':'no'}):
            with self.assertRaisesRegex(RuntimeError,'nicht verbunden'):h.pair('AA:BB:CC:DD:EE:FF')
