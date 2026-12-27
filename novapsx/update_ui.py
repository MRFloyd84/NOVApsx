# SPDX-License-Identifier: GPL-3.0-only
from __future__ import annotations
import logging
import os
import queue
import textwrap
from . import __version__
from .updates import (check_release, download_and_stage, mark_ready, install_root,
                      local_versions, read_state, stage_local_rollback, version_tuple)

class UpdateMixin:
    def _init_update(self):
        self.update_selection = 0
        self.update_busy = False
        self.update_release = None
        self.update_message = "Bereit zur Prüfung"
        self.update_results = queue.SimpleQueue()
        self.update_exit = False
        self.update_frames = 0
        self.update_versions = ()
        self.update_previous = None
        self.update_note_page = 0

    def _open_updates(self):
        self.state = "updates"
        self.update_selection = 0
        self.update_versions = ()
        self.update_previous = None
        if os.environ.get("NOVAPSX_INSTALL_ROOT"):
            try:
                root = install_root()
                self.update_versions = local_versions(root)
                state = read_state(root)
                if state.get("active") == __version__ and not state.get("pending"):
                    self.update_previous = next((v for v in self.update_versions
                        if version_tuple(v) < version_tuple(__version__)), None)
            except (OSError, ValueError, RuntimeError):
                self.update_message = "Updatezustand nicht verfügbar"

    def _update_move(self, dx, dy):
        if self.update_busy:
            return
        if self.state in {"update_confirm", "update_rollback"}:
            self.update_selection = (self.update_selection + (dy or dx)) % 2
        elif self.state == "update_notes":
            self.update_note_page = max(0, min(self._update_page_count()-1, self.update_note_page + (dy or dx)))
        else:
            self.update_selection = (self.update_selection + (dy or dx)) % 5

    def _update_lines(self):
        notes = getattr(self.update_release, "notes", "") or self._t("Keine Änderungsnotizen verfügbar")
        return [line for p in notes.splitlines() for line in (textwrap.wrap(p, 60) or [""])][:60] or ["—"]

    def _update_page_count(self):
        return max(1, (len(self._update_lines()) + 8)//9)

    def _update_confirm(self):
        if self.update_busy:
            return
        if self.state == "update_notes":
            self.state = "updates"
            self.update_selection = 2
        elif self.state == "update_rollback":
            confirm = self.update_selection == 0
            self.state = "updates"
            self.update_selection = 3
            if confirm and self.update_previous and os.environ.get("NOVAPSX_INSTALL_ROOT"):
                target = self.update_previous
                self._update_start("rollback", lambda: stage_local_rollback(install_root(), __version__, target))
        elif self.state == "update_confirm":
            confirm = self.update_selection == 0
            self.state = "updates"
            self.update_selection = 1
            if not confirm:
                return
            release = self.update_release
            if not os.environ.get("NOVAPSX_INSTALL_ROOT"):
                self.update_message = "Update momentan nicht möglich"
                return
            if release is not None:
                self._update_start("install", lambda: download_and_stage(release))
        elif self.update_selection == 0:
            self.update_release = None
            self._update_start("check", check_release)
        elif self.update_selection == 1 and self.update_release is not None:
            self.state = "update_confirm"
            self.update_selection = 1
        elif self.update_selection == 2:
            self.state = "update_notes"
            self.update_note_page = 0
        elif self.update_selection == 3 and self.update_previous:
            self.state = "update_rollback"
            self.update_selection = 1
        elif self.update_selection == 4:
            self.state = "hub"

    def _update_start(self, action, fn):
        self.update_busy = True
        self.update_message = "Prüfung läuft …" if action == "check" else "Update wird vorbereitet …"
        def worker():
            try:
                self.update_results.put((action, fn(), None))
            except Exception as exc:
                logging.getLogger(__name__).warning("NovaPSX update %s failed: %s", action, exc)
                self.update_results.put((action, None, str(exc)))
        if not self._start_background_task("update", worker):
            self.update_busy = False
            self.update_message = "Update momentan nicht möglich"

    def _update_tick(self):
        while True:
            try:
                action, result, error = self.update_results.get_nowait()
            except queue.Empty:
                break
            self.update_busy = False
            if error is not None:
                self.update_message = "Fehler – Details im Systemprotokoll"
            elif action == "check":
                self.update_release = result
                self.update_message = "Neue Version verfügbar" if result else "Keine neuere stabile Version"
                self.update_selection = 1 if result else 0
            else:
                self.update_message = "Update vorbereitet – Neustart"
                self.update_exit = True
        return self.update_exit

    def _update_after_frame(self):
        if self.update_frames < 120:
            self.update_frames += 1
            if self.update_frames == 120:
                mark_ready()

    def _draw_updates(self):
        from .ui import BLUE_DARK, MUTED, TEXT
        heading = self.font_title.render(self._t("SOFTWARE-UPDATE"), True, BLUE_DARK)
        self.screen.blit(heading, (80, 52))
        panel = self.pg.Rect(80, 145, 800, 490)
        self._panel(panel)
        available = self.update_release.version if self.update_release else "—"
        if self.state in {"update_confirm", "update_rollback"}:
            rollback = self.state == "update_rollback"
            rows = (("VORHERIGE VERSION STARTEN" if rollback else "UPDATE INSTALLIEREN",
                     self.update_previous if rollback else available), ("ABBRECHEN", ""))
            self._draw_option_rows(panel, rows, min(self.update_selection, 1), row_height=80, top_offset=70)
            note = ("Nur Laufzeitversion; Spielstände bleiben erhalten." if rollback else
                    "Menü startet neu. Spielstände und Einstellungen bleiben erhalten.")
            if rollback:
                self.screen.blit(self.font_small.render(self._t("Alte Updater können eine bereits vorhandene Version ablehnen."), True, MUTED), (panel.left+30,panel.bottom-78))
        elif self.state == "update_notes":
            for i, line in enumerate(self._update_lines()[self.update_note_page*9:self.update_note_page*9+9]):
                self.screen.blit(self.font_small.render(self._ellipsize(self.font_small, line, 730), True, TEXT), (110, 178+i*42))
            note = f"{self.update_note_page+1}/{self._update_page_count()} · " + self._t("Links/Rechts: Seite · Kreis: zurück")
        else:
            rows = (("INSTALLIERTE VERSION", __version__), ("VERFÜGBARE VERSION", available),
                    ("LOKALE VERSIONEN", " · ".join(self.update_versions[:4]) or "—"))
            self._draw_info_rows(panel, rows, row_step=39, start_offset=10)
            buttons = (("NACH UPDATES SUCHEN", "GitHub"), ("UPDATE INSTALLIEREN", available),
                       ("ÄNDERUNGSNOTIZEN", available), ("VORHERIGE VERSION STARTEN", self.update_previous or "N/V"), ("ZURÜCK", ""))
            self._draw_option_rows(panel, buttons, self.update_selection, row_height=54, top_offset=137)
            note = self.update_message
        self.screen.blit(self.font_small.render(self._ellipsize(self.font_small, self._t(note), 732), True, MUTED), (panel.left+30,panel.bottom-40))
