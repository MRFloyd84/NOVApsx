# SPDX-License-Identifier: GPL-3.0-only
from __future__ import annotations
import logging
import os
import queue
from . import __version__
from .updates import check_release, download_and_stage, mark_ready

class UpdateMixin:
    def _init_update(self):
        self.update_selection = 0
        self.update_busy = False
        self.update_release = None
        self.update_message = "Bereit zur Prüfung"
        self.update_results = queue.SimpleQueue()
        self.update_exit = False
        self.update_frames = 0

    def _open_updates(self):
        self.state = "updates"
        self.update_selection = 0

    def _update_move(self, dx, dy):
        if not self.update_busy:
            self.update_selection = (self.update_selection + (dy or dx)) % 3

    def _update_confirm(self):
        if self.update_busy:
            return
        if self.state == "update_confirm":
            self.state = "updates"
            if self.update_selection != 0:
                return
            release = self.update_release
            if not os.environ.get("NOVAPSX_INSTALL_ROOT"):
                self.update_message = "Update momentan nicht möglich"
                return
            if release is None:
                return
            self._update_start("install", lambda: download_and_stage(release))
        elif self.update_selection == 0:
            self.update_release = None
            self._update_start("check", check_release)
        elif self.update_selection == 1 and self.update_release is not None:
            self.state = "update_confirm"
            self.update_selection = 1  # cancel is preselected
        elif self.update_selection == 2:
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
        # Reuse the current console rendering and controller navigation.
        from .ui import BLUE_DARK, MUTED
        heading = self.font_title.render(self._t("SOFTWARE-UPDATE"), True, BLUE_DARK)
        self.screen.blit(heading, (80, 52))
        panel = self.pg.Rect(80, 145, 800, 470)
        self._panel(panel)
        available = self.update_release.version if self.update_release else "—"
        if self.state == "update_confirm":
            rows = (("UPDATE INSTALLIEREN", available), ("ABBRECHEN", ""))
            self._draw_option_rows(panel, rows, min(self.update_selection, 1), row_height=80, top_offset=70)
            note = "Menü startet neu. Spielstände und Einstellungen bleiben erhalten."
        else:
            rows = (("INSTALLIERTE VERSION", __version__), ("VERFÜGBARE VERSION", available))
            self._draw_info_rows(panel, rows, row_step=50, start_offset=20)
            buttons = (("NACH UPDATES SUCHEN", "GitHub"), ("UPDATE INSTALLIEREN", available), ("ZURÜCK", ""))
            self._draw_option_rows(panel, buttons, self.update_selection, row_height=68, top_offset=130)
            note = self.update_message
        self.screen.blit(self.font_small.render(self._t(note), True, MUTED), (panel.left+30,panel.bottom-40))
