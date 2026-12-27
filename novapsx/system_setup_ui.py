# SPDX-License-Identifier: GPL-3.0-only
"""Console-operated connectivity setup, kept separate from game/session UI."""
import queue
import string
from .connectivity import ConnectivityManager, COUNTRIES

KEYS = tuple(string.ascii_lowercase + string.ascii_uppercase + string.digits + string.punctuation + ' ')
TEXT_KEYS = KEYS + ('⌫', 'OK')
SYSTEM_STATES = {'connectivity', 'wifi', 'wifi_country', 'ssh', 'setup_text'}


class SystemSetupMixin:
    def _init_connectivity(self):
        self.connectivity_manager = ConnectivityManager()
        self.connectivity_results = queue.Queue()
        self.connectivity_busy = False
        self.connectivity_selection = 0
        self.wifi_networks = []
        self.wifi_country = 'DE'
        self.wifi_country_set = False
        self.connectivity_info = {'addresses': [], 'ssh': False, 'user': 'nova-admin'}
        self.ssh_password = ''
        self.text_value = ''
        self.text_callback = None

    def _system_request(self, action, **values):
        if self.connectivity_busy:return
        self.connectivity_busy = True
        self.error = ''
        def worker():
            try:
                result = self.connectivity_manager.request(action, **values)
                self.connectivity_results.put((True, result, action))
            except RuntimeError as exc:
                self.connectivity_results.put((False, str(exc), action))
            finally:
                values.clear()
        if not self._start_background_task('connectivity', worker):
            self.connectivity_busy = False
            values.clear()

    def _apply_connectivity_results(self):
        if not hasattr(self, 'connectivity_results'):return
        while True:
            try:success, result, action = self.connectivity_results.get_nowait()
            except queue.Empty:return
            self.connectivity_busy = False
            if not success:
                self.error = result
                continue
            if 'networks' in result:
                self.wifi_networks = result['networks']
                self.connectivity_selection = 0
            if 'addresses' in result:self.connectivity_info = result
            if action == 'wifi-country':
                self.wifi_country_set = True
                self.state = 'wifi'
            self.status = 'Systemeinrichtung aktualisiert'

    def _open_connectivity(self, state='connectivity'):
        self.state = state
        self.connectivity_selection = 0
        self.error = ''
        if state == 'wifi':
            if not self.wifi_country_set:self.state = 'wifi_country'
            else:self._system_request('wifi-scan')
        else:self._system_request('status')

    def _connectivity_rows(self):
        if self.state == 'connectivity':
            return [('WLAN EINRICHTEN', ''), ('SSH EINRICHTEN', ''), ('BLUETOOTH-CONTROLLER', ''), ('ZURÜCK', '')]
        if self.state == 'wifi_country':return [(code, '') for code in COUNTRIES] + [('ZURÜCK', '')]
        if self.state == 'wifi':
            rows = [('NEU SUCHEN', ''), ('WLAN-LAND', self.wifi_country)]
            for net in self.wifi_networks:
                detail = str(net['signal'])+' % · '+(net['security'] or 'OFFEN')
                if not net['supported']:detail = 'Andere Anmeldung erforderlich'
                rows.append((net['ssid'], detail))
            return rows+[('ZURÜCK', '')]
        if self.state == 'ssh':
            return [('PASSWORT SETZEN UND SSH AKTIVIEREN', ''), ('SSH DEAKTIVIEREN', ''), ('STATUS AKTUALISIEREN', ''), ('ZURÜCK', '')]
        return []

    def _system_move(self, dx, dy):
        if self.connectivity_busy:return
        if self.state == 'setup_text':
            self.text_cursor = (self.text_cursor + (dy*12 if dy else dx)) % len(TEXT_KEYS)
        else:
            self.connectivity_selection = (self.connectivity_selection + (dy or dx)) % len(self._connectivity_rows())

    def _system_confirm(self):
        if self.connectivity_busy:return
        index = self.connectivity_selection
        if self.state == 'setup_text':
            key = TEXT_KEYS[self.text_cursor]
            if key == '⌫':self.text_value = self.text_value[:-1]
            elif key == 'OK':self._finish_setup_text()
            elif len(self.text_value) < self.text_limit:self.text_value += key
        elif self.state == 'connectivity':
            if index == 0:self._open_connectivity('wifi')
            elif index == 1:self._open_connectivity('ssh')
            elif index == 2:
                self.bluetooth_return_state = 'connectivity'
                self._open_bluetooth()
            else:self._system_back()
        elif self.state == 'wifi_country':
            if index == len(COUNTRIES):self._system_back()
            else:
                self.wifi_country = COUNTRIES[index]
                self._system_request('wifi-country', country=self.wifi_country)
        elif self.state == 'wifi':
            if index == 0:self._system_request('wifi-scan')
            elif index == 1:self.state = 'wifi_country';self.connectivity_selection=0
            elif index == len(self.wifi_networks)+2:self._system_back()
            else:
                network = self.wifi_networks[index-2]
                if not network['supported']:
                    self.error = 'Dieses WLAN benötigt eine andere Anmeldung.'
                    return
                self.wifi_selected = network['ssid']
                if network['security'] in {'', '--'}:self._wifi_password('')
                else:self._open_setup_text('WLAN-PASSWORT', self._wifi_password, 64)
        elif self.state == 'ssh':
            if index == 0:
                self.ssh_password = ''
                self._open_setup_text('SSH-PASSWORT · MINDESTENS 12 ZEICHEN', self._ssh_first, 128)
            elif index == 1:self._system_request('ssh-disable')
            elif index == 2:self._system_request('status')
            else:self._system_back()

    def _open_setup_text(self, title, callback, limit):
        self.text_return_state = self.state
        self.text_title = title
        self.text_value = ''
        self.text_cursor = 0
        self.text_callback = callback
        self.text_limit = limit
        self.state = 'setup_text'

    def _finish_setup_text(self):
        value = self.text_value
        callback = self.text_callback
        self.text_value = ''
        self.text_callback = None
        self.state = self.text_return_state
        callback(value)

    def _wifi_password(self, password):
        self.state = 'wifi'
        self._system_request('wifi-connect', country=self.wifi_country, ssid=self.wifi_selected, password=password)

    def _ssh_first(self, password):
        self.state = 'ssh'
        if len(password)<12:
            self.error = 'SSH-Passwort muss mindestens 12 Zeichen haben.'
            return
        self.ssh_password = password
        self._open_setup_text('SSH-PASSWORT WIEDERHOLEN', self._ssh_second, 128)

    def _ssh_second(self, password):
        first = self.ssh_password
        self.ssh_password = ''
        self.state = 'ssh'
        if password != first:
            self.error = 'Passwörter stimmen nicht überein.'
            return
        self._system_request('ssh-enable', password=password)

    def _system_back(self):
        if self.connectivity_busy:return True
        if self.state == 'setup_text':
            self.text_value = '';self.ssh_password = '';self.text_callback = None
            self.state = self.text_return_state
        elif self.state == 'connectivity':
            self.state = 'setup' if self.setup_active else 'settings'
        elif self.setup_active:self.state = 'setup'
        else:self.state = 'connectivity'
        self.connectivity_selection = 0
        return True

    def _system_text_key(self, event):
        if self.state != 'setup_text':return False
        if event.key == self.pg.K_ESCAPE:self._system_back()
        elif event.key == self.pg.K_BACKSPACE:self.text_value = self.text_value[:-1]
        elif event.key == self.pg.K_RETURN:self._finish_setup_text()
        elif event.key in {self.pg.K_LEFT,self.pg.K_RIGHT,self.pg.K_UP,self.pg.K_DOWN}:return False
        else:
            char = getattr(event,'unicode','')
            if char and char.isprintable() and len(self.text_value)<self.text_limit:self.text_value += char
        return True

    def _draw_system_setup(self):
        blue = (32,68,128); muted = (95,105,125); text = (35,40,50)
        title = self.text_title if self.state == 'setup_text' else {'wifi':'WLAN EINRICHTEN','wifi_country':'WLAN-LAND','ssh':'SSH EINRICHTEN','connectivity':'VERBINDUNGEN'}[self.state]
        self.screen.blit(self.font_large.render(self._ellipsize(self.font_large, self._t(title), 800), True, blue), (80,55))
        panel = self.pg.Rect(80,125,800,490);self._panel(panel)
        if self.state == 'setup_text':
            shown = '•'*min(len(self.text_value),48)
            self.screen.blit(self.font.render(shown,True,text),(110,150))
            for index,key in enumerate(TEXT_KEYS):
                row,col=divmod(index,12)
                rect=self.pg.Rect(107+col*62,200+row*40,56,34)
                self.pg.draw.rect(self.screen,blue if index==self.text_cursor else (220,224,232),rect)
                label = '␣' if key==' ' else key
                rendered=self.font_small.render(label,True,(255,255,255) if index==self.text_cursor else text)
                self.screen.blit(rendered,rendered.get_rect(center=rect.center))
            hint='Steuerkreuz: Zeichen · X: wählen · OK: übernehmen · Kreis: abbrechen'
        else:
            addresses = ', '.join(self.connectivity_info.get('addresses', [])) or self._t('Keine IP-Adresse')
            if self.state == 'ssh':
                info = self._t('SSH AKTIV' if self.connectivity_info['ssh'] else 'SSH AUS')+' · nova-admin'
                self.screen.blit(self.font_small.render(info,True,text),(110,142))
                self.screen.blit(self.font_small.render(self._ellipsize(self.font_small,addresses,730),True,muted),(110,167))
            rows=self._connectivity_rows();visible=7
            start=max(0,self.connectivity_selection-visible+1)
            for offset,(label,detail) in enumerate(rows[start:start+visible]):
                selected=start+offset==self.connectivity_selection
                rect=self.pg.Rect(105,200+offset*48,750,43)
                if selected:self.pg.draw.rect(self.screen,blue,rect)
                # SSIDs are user data, not translation keys.
                is_ssid=self.state=='wifi' and 2<=start+offset<2+len(self.wifi_networks)
                left=self._ellipsize(self.font_small,label if is_ssid else self._t(label),440)
                right=self._ellipsize(self.font_small,self._t(detail),265)
                color=(255,255,255) if selected else text
                self.screen.blit(self.font_small.render(left,True,color),(rect.left+10,rect.top+10))
                rendered=self.font_small.render(right,True,color)
                self.screen.blit(rendered,(rect.right-rendered.get_width()-10,rect.top+10))
            hint = 'AKTION LÄUFT …' if self.connectivity_busy else 'Steuerkreuz: Auswahl · X: bestätigen · Kreis: zurück.'
        self.screen.blit(self.font_small.render(self._t(hint),True,muted),(105,580))
