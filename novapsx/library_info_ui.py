# SPDX-License-Identifier: GPL-3.0-only
"""Background library enrichment; catalogue commits and sorting stay on UI thread."""
from collections import deque
from pathlib import Path
import queue
import time
from .ps1_metadata import MetadataCancelled, load_metadata_index, ordered_games
from .catalog import game_key
from .artwork import find_cover

INFO_STATES = {'metadata_status', 'game_details', 'game_description'}


class LibraryInfoMixin:
    def _init_library_info(self):
        self.metadata_index = None
        self.metadata_results = queue.Queue()
        self.metadata_pending = deque()
        self.metadata_cover_pending = deque()
        self.metadata_busy = False
        self.metadata_retry_at = 0.0
        self.metadata_selection_status = 0
        self.details_selection = 0
        self.description_scroll = 0
        self.metadata_progress = {'total':0,'done':0,'matched':0,'ambiguous':0,'unmatched':0}
        self.metadata_message = ''
        self.metadata_refresh_requested = False
        self.metadata_signature = None
        self.metadata_generation = 0
        self.metadata_full_scan_requested = False
        self.metadata_manual_covers = False

    def _sort_library(self):
        selected = self.library_games[self.game_selection] if self.library_games and self.game_selection<len(self.library_games) else None
        mode = self.config.get('library',{}).get('sort','year')
        self.library_games = ordered_games(self.library_games,self.catalog,mode)
        if selected in self.library_games:self.game_selection = self.library_games.index(selected)
        self.scroll = max(0,self.game_selection-5)

    def _schedule_library_info(self, *, refresh=False):
        if not refresh and not self.config.get('library',{}).get('download_game_details',True):return
        signature=tuple((game_key(g),str(g.path)) for g in self.games)
        if signature==self.metadata_signature and not refresh:return
        self.metadata_signature=signature
        self.metadata_generation+=1
        self.metadata_pending = deque(self.games)
        self.metadata_cover_pending = deque(self.library_games)
        self.metadata_progress = {'total':len(self.games),'done':0,'matched':0,'ambiguous':0,'unmatched':0}
        if refresh:
            self.metadata_manual_covers = True
            self.metadata_refresh_requested = True
            self.metadata_retry_at = 0
            self.cover_failures.clear()
            self.cover_cache.clear()

    def _rescan_all_game_info(self):
        """One controller action: discover files first, then refresh online data."""
        if self.metadata_full_scan_requested:
            return
        self.metadata_full_scan_requested = True
        self.metadata_message = 'Alle Spiele werden auf dem Laufwerk gesucht …'
        self.refresh_async(clear_error=False, force_library_scan=True)

    def _finish_game_info_scan(self, *, scanned, error):
        if not self.metadata_full_scan_requested:
            return False
        if error or not scanned:
            self.metadata_full_scan_requested = False
            self.metadata_message = 'Spielsuche fehlgeschlagen. Vorhandene Daten bleiben erhalten.'
            return True
        self.metadata_full_scan_requested = False
        self._schedule_library_info(refresh=True)
        self.metadata_message = 'Online-Abgleich gestartet. Uneindeutige Spiele bleiben offen.'
        return True

    def _advance_library_info(self):
        if self.state=='launching' or self.background_work.paused or self.metadata_full_scan_requested:return
        if self.metadata_busy:return
        generation=self.metadata_generation
        if self.metadata_pending and time.monotonic()>=self.metadata_retry_at:
            if self.metadata_index is None or self.metadata_refresh_requested:
                self.metadata_busy = True
                refresh = self.metadata_refresh_requested
                self.metadata_refresh_requested = False
                def load():
                    try:
                        index = load_metadata_index(self.catalog.path.parent/'metadata-cache',refresh=refresh,cancel=lambda: self.background_work.paused)
                        self.metadata_results.put(('index',index,generation))
                    except MetadataCancelled:
                        self.metadata_results.put(('cancelled',None,generation))
                    except Exception:
                        self.metadata_results.put(('error','PS1-Spieldaten nicht verfügbar. Vorhandene Daten bleiben erhalten.',generation))
                if not self._start_background_task('metadata',load):self.metadata_busy=False
                return
            # A small batch yields to launch, navigation and newly connected drives.
            batch=[]
            while self.metadata_pending and len(batch)<24:batch.append(self.metadata_pending.popleft())
            self.metadata_busy=True
            def match():
                try:self.metadata_results.put(('matches',[(g,self.metadata_index.match(g)) for g in batch],generation))
                except Exception:self.metadata_results.put(('error','Spieldaten konnten nicht zugeordnet werden.',generation))
            if not self._start_background_task('metadata',match):
                self.metadata_pending.extendleft(reversed(batch));self.metadata_busy=False
            return
        if self.cover_downloads or (not self.metadata_manual_covers and not self.config.get('library',{}).get('download_missing_covers',True)):return
        if not self.metadata_pending and not self.metadata_cover_pending:
            self.metadata_manual_covers = False
        for _ in range(min(16,len(self.metadata_cover_pending))):
            game=self.metadata_cover_pending.popleft()
            if game_key(game) in self.cover_failures:continue
            if find_cover(game,self.catalog.path.parent/'covers') is not None:continue
            self._queue_cover_download(game,delay_seconds=0)
            break

    def _apply_library_info_results(self):
        if not hasattr(self,'metadata_results'):return
        while True:
            try:kind,result,generation=self.metadata_results.get_nowait()
            except queue.Empty:return
            self.metadata_busy=False
            if kind!='index' and generation!=self.metadata_generation:continue
            if kind=='cancelled':
                self.metadata_retry_at=time.monotonic()+1
            elif kind=='index':
                self.metadata_index=result
                self.metadata_message='PS1-Spieldaten geladen'
            elif kind=='matches':
                try:
                    self.catalog.apply_metadata_matches(result)
                    for _,match in result:
                        self.metadata_progress['done']+=1
                        self.metadata_progress[match.status]+=1
                    self._sort_library()
                    self.today_then_text=self.catalog.today_then(self.library_games)
                    self.metadata_message='Spieldaten zugeordnet'
                except (OSError,RuntimeError):
                    self.metadata_pending.extendleft(reversed([game for game,_ in result]))
                    self.metadata_retry_at=time.monotonic()+600
                    self.metadata_message='Spieldaten konnten nicht gespeichert werden.'
            else:
                self.metadata_retry_at=time.monotonic()+600
                self.metadata_message=result

    def _toggle_library_sort(self):
        settings=self.config.setdefault('library',{})
        previous=settings.get('sort','year')
        settings['sort']='title' if previous=='year' else 'year'
        try:
            from .config import save_config
            save_config(self.config,self.config_path)
        except (OSError,RuntimeError) as exc:
            settings['sort']=previous;self.error=str(exc);return
        self._sort_library()

    def _info_move(self,dx,dy):
        if self.state=='metadata_status':self.metadata_selection_status=(self.metadata_selection_status+(dy or dx))%3
        elif self.state=='game_details':self.details_selection=(self.details_selection+(dy or dx))%3
        else:
            lines=self._wrapped_lines(self.font,self.catalog.record(self.room_game).get('metadata',{}).get('description',''),740)
            self.description_scroll=max(0,min(max(0,len(lines)-13),self.description_scroll+(dy or dx)))

    def _info_confirm(self):
        if self.state=='metadata_status':
            if self.metadata_selection_status==0:self._toggle_library_sort()
            elif self.metadata_selection_status==1:
                self._rescan_all_game_info()
            else:self.state='settings'
        elif self.state=='game_details':
            if self.details_selection==0:self.state='game_metadata';self.metadata_selection=0
            elif self.details_selection==1:self.state='game_description';self.description_scroll=0
            else:self.state='gameroom'
        else:self.state='game_details'

    def _draw_info_screen(self):
        blue=(32,68,128);text=(35,40,50);muted=(95,105,125)
        heading='SPIELEINFOS & JAHRE' if self.state=='metadata_status' else 'SPIELDETAILS'
        self.screen.blit(self.font_large.render(self._t(heading),True,blue),(80,55))
        panel=self.pg.Rect(80,125,800,490);self._panel(panel)
        if self.state=='metadata_status':
            p=self.metadata_progress
            values=(('BEARBEITET',f"{p['done']} / {p['total']}"),('ZUGEORDNET',str(p['matched'])),('MEHRDEUTIG',str(p['ambiguous'])),('OHNE TREFFER',str(p['unmatched'])))
            for i,(label,value) in enumerate(values):
                rendered=self.font.render(self._t(label)+': '+value,True,text)
                self.screen.blit(rendered,(110,150+i*36))
            message=self._ellipsize(self.font_small,self._t(self.metadata_message),735)
            covers=self._t('COVER-AUFTRÄGE')+': '+str(len(self.metadata_cover_pending)+len(self.cover_downloads))
            self.screen.blit(self.font_small.render(covers,True,muted),(110,292))
            self.screen.blit(self.font_small.render(message,True,muted),(110,320))
            mode='NACH JAHR' if self.config.get('library',{}).get('sort','year')=='year' else 'ALPHABETISCH'
            rows=(('SORTIERUNG',mode),('ALLE SPIELE ABGLEICHEN',''),('ZURÜCK',''))
            self._draw_option_rows(self.pg.Rect(80,350,800,225),rows,self.metadata_selection_status,row_height=65)
            return
        game=self.room_game
        if game is None:return
        metadata=self.catalog.record(game).get('metadata',{})
        if self.state=='game_description':
            description=metadata.get('description') or self._t('KEINE BESCHREIBUNG VORHANDEN')
            lines=self._wrapped_lines(self.font,description,740)
            for i,line in enumerate(lines[self.description_scroll:self.description_scroll+13]):
                self.screen.blit(self.font.render(line,True,text),(110,150+i*30))
            return
        title=self._ellipsize(self.font,game.title,730)
        self.screen.blit(self.font.render(title,True,blue),(110,145))
        players=metadata.get('players')
        source=self.catalog.record(game).get('metadata_sources',{}).get('players')
        values=(('ERSCHEINUNGSJAHR',str(metadata.get('year') or 'OFFEN')),('VERÖFFENTLICHUNG',metadata.get('release_date') or 'OFFEN'),('GENRE',metadata.get('genre') or 'UNBEKANNT'),('ENTWICKLER',metadata.get('developer') or 'OFFEN'),('PUBLISHER',metadata.get('publisher') or 'OFFEN'),('SPIELER',str(players) if players and source!='default' else 'OFFEN'),('REGION',metadata.get('region') or 'UNBEKANNT'),('SPIELKENNUNG',metadata.get('serial') or 'OFFEN'))
        for i,(label,value) in enumerate(values):
            col=i%2;row=i//2;x=110+col*380;y=195+row*57
            self.screen.blit(self.font_tiny.render(self._t(label),True,muted),(x,y))
            rendered=self._ellipsize(self.font_small,self._t(str(value)) if value in ('OFFEN','UNBEKANNT') else str(value),355)
            self.screen.blit(self.font_small.render(rendered,True,text),(x,y+22))
        lookup=self.catalog.record(game).get('metadata_lookup',{})
        status={'matched':'ZUGEORDNET','ambiguous':'MEHRDEUTIG','unmatched':'OHNE TREFFER'}.get(lookup.get('status'),'OFFEN')
        line=self._t('ZUORDNUNG')+': '+self._t(status)+' · '+lookup.get('source','gamelist.xml / manuell')
        self.screen.blit(self.font_tiny.render(self._ellipsize(self.font_tiny,line,735),True,muted),(110,430))
        rows=(('ANGABEN BEARBEITEN',''),('BESCHREIBUNG LESEN',''),('ZURÜCK',''))
        self._draw_option_rows(self.pg.Rect(80,450,800,150),rows,self.details_selection,row_height=46)
