# SPDX-License-Identifier: GPL-3.0-only
"""Controller-operated, background-work-gated graphics installation screen."""
from __future__ import annotations

import queue
import threading
from pathlib import Path

from . import graphics_manager as manager
from .launcher import novapsx_data_root

GRAPHICS_MANAGER_STATES = {"graphics_manager", "graphics_manager_confirm", "graphics_manager_sessions"}


class GraphicsManagerMixin:
    def _init_graphics_manager(self):
        self.graphics_manager_selection = 0
        self.graphics_manager_snapshot = None
        self.graphics_manager_queue = queue.SimpleQueue()
        self.graphics_manager_busy = ""
        self.graphics_manager_message = ""
        self.graphics_manager_cancel = threading.Event()
        self.graphics_manager_done = threading.Event()
        self.graphics_manager_done.set()
        self.graphics_manager_session_index = 0

    def _open_graphics_manager(self):
        self.state = "graphics_manager"
        self.graphics_manager_selection = 0
        self._graphics_manager_task(False)

    def _graphics_manager_task(self, install):
        if self.graphics_manager_busy:
            return
        self.graphics_manager_busy = "build" if install else "scan"
        self.graphics_manager_message = "Grafik-Build wird vorbereitet" if install else "Grafikkomponenten werden geprüft"
        self.graphics_manager_cancel.clear()
        self.graphics_manager_done.clear()
        home = Path.home()
        root = novapsx_data_root(self.config.get("emulator", {}), home)
        def worker():
            try:
                view = (manager.build(home, root, self.graphics_manager_cancel,
                        lambda message: self.graphics_manager_queue.put(("progress", message)))
                        if install else manager.snapshot(home))
                self.graphics_manager_queue.put(("done", (view, "Grafikkomponenten geprüft")))
            except Exception as exc:
                # A failed or cancelled installation never changes a profile.
                try:
                    view = manager.snapshot(home)
                except Exception:
                    view = None
                self.graphics_manager_queue.put(("done", (view, str(exc))))
            finally:
                self.graphics_manager_done.set()
        if not self._start_background_task("graphics-manager", worker):
            self.graphics_manager_busy = ""
            self.graphics_manager_done.set()
            self.graphics_manager_message = "Grafikprüfung nicht verfügbar"

    def _graphics_manager_tick(self):
        if not hasattr(self, "graphics_manager_queue"):
            return
        while True:
            try:
                kind, value = self.graphics_manager_queue.get_nowait()
            except queue.Empty:
                return
            if kind == "progress":
                self.graphics_manager_message = value
            else:
                self.graphics_manager_snapshot, self.graphics_manager_message = value
                self.graphics_manager_busy = ""

    def _graphics_manager_move(self, dx, dy):
        if self.graphics_manager_busy:
            return
        delta = dy or dx
        if self.state == "graphics_manager_confirm":
            self.graphics_manager_selection = (self.graphics_manager_selection + delta) % 2
        elif self.state == "graphics_manager_sessions":
            count = len(manager.recent_graphics_sessions(self.catalog.data.get("sessions", [])))
            if count:
                self.graphics_manager_session_index = (self.graphics_manager_session_index + delta) % count
        else:
            self.graphics_manager_selection = (self.graphics_manager_selection + delta) % 4

    def _graphics_manager_confirm(self):
        if self.graphics_manager_busy:
            return
        if self.state == "graphics_manager_confirm":
            selected = self.graphics_manager_selection
            self.state = "graphics_manager"
            self.graphics_manager_selection = 1
            if selected == 1:
                self._graphics_manager_task(True)
        elif self.state == "graphics_manager_sessions":
            self.state = "graphics_manager"
        elif self.graphics_manager_selection == 0:
            self._graphics_manager_task(False)
        elif self.graphics_manager_selection == 1:
            snapshot = self.graphics_manager_snapshot
            if snapshot and snapshot.can_build:
                self.state = "graphics_manager_confirm"
                self.graphics_manager_selection = 0
            elif snapshot and snapshot.ready:
                self.graphics_manager_message = "Grafik-Builds bereits geprüft installiert"
            else:
                self.graphics_manager_message = "Build-Voraussetzungen prüfen; nichts verändert."
        elif self.graphics_manager_selection == 2:
            self.graphics_manager_session_index = 0
            self.state = "graphics_manager_sessions"
        else:
            self.state = "hub"

    def _graphics_manager_back(self):
        if self.graphics_manager_busy:
            if self.graphics_manager_busy == "build":
                self.graphics_manager_cancel.set()
                self.graphics_manager_message = "Abbruch läuft …"
            return True
        if self.state in {"graphics_manager_confirm", "graphics_manager_sessions"}:
            previous = self.state
            self.state = "graphics_manager"
            self.graphics_manager_selection = 1 if previous == "graphics_manager_confirm" else 2
        else:
            self.state = "hub"
        return True

    def _graphics_manager_shutdown(self):
        if getattr(self, "graphics_manager_busy", "") == "build":
            self.graphics_manager_cancel.set()
            self.graphics_manager_done.wait(timeout=8)

    def _draw_graphics_manager(self):
        from .ui import BLUE_DARK, TEXT, MUTED, GREEN, RED
        heading = self.font_title.render(self._t("NOVA GRAPHICS MANAGER"), True, BLUE_DARK)
        self.screen.blit(heading, (80, 48))
        panel = self.pg.Rect(80, 122, 800, 515)
        self._panel(panel)
        def line(value, offset, color=TEXT, font=None):
            font = font or self.font_small
            rendered = font.render(self._ellipsize(font, value, panel.width - 64), True, color)
            self.screen.blit(rendered, (panel.left + 32, panel.top + offset))
        if self.state == "graphics_manager_confirm":
            line(self._t("Fehlende Komponenten lokal bauen?"), 33, font=self.font_large)
            line(self._t("Internet und mindestens 5 GiB freier Speicher erforderlich."), 94)
            line(self._t("Der Build kann längere Zeit dauern. Währenddessen keine Spiele starten."), 132)
            line(self._t("Vorhandene Builds, Spielstände und System-Emulator bleiben unangetastet."), 170)
            self._draw_option_rows(panel, (("ABBRECHEN", ""), ("BUILD STARTEN", "")),
                                   self.graphics_manager_selection, row_height=64, top_offset=290)
            return
        if self.state == "graphics_manager_sessions":
            entries = manager.recent_graphics_sessions(self.catalog.data.get("sessions", []))
            if not entries:
                line(self._t("Noch keine abgeschlossene NOVA Graphics-Sitzung."), 40)
            else:
                index = min(self.graphics_manager_session_index, len(entries)-1)
                entry = entries[index]
                perf = entry["performance"]
                opts = perf["launch_settings"]
                line(f"{index+1}/{len(entries)} · {entry.get('title', '')}", 28, font=self.font_large)
                line(f"{self._t('Startprofil')}: {opts.get('nova_graphics_output', '–')} · {opts.get('nova_graphics_scale', '–')}", 92)
                line(f"V3D: {self._graphics_evidence(perf.get('nova_graphics_v3d'))}", 128)
                line(f"Vulkan: {perf.get('nova_graphics_output_reported') or '–'} · NOVA Sharp: {self._graphics_evidence(perf.get('nova_graphics_shader_compiled'))}", 164)
                metric = lambda key: "–" if perf.get(key) is None else str(perf[key])
                line(f"FPS: {metric('fps')} · CPU: {metric('average_cpu_percent')} % · RAM: {metric('peak_rss_mb')} MB", 200)
                line(f"{self._t('Exit-Code')}: {entry.get('exit_code', '–')}", 236)
                card = perf.get("nova_graphics_card_import") or {}
                card_status = card.get("status", "–") if isinstance(card, dict) else "–"
                line(f"{self._t('Memory-Card-Übernahme')}: {self._t(card_status)}", 272)
            line(self._t("Messwerte aus Sitzungslogs, keine automatische Benchmark-Messung."), 360, MUTED)
            line(self._t("Links/Rechts: Sitzung · Kreis: zurück"), 448, BLUE_DARK)
            return
        snap = self.graphics_manager_snapshot
        if snap:
            labels = {"verified": "GEPRÜFT", "missing": "FEHLT", "invalid": "UNGÜLTIG"}
            line(f"SwanStation: {self._t(labels[snap.core])}", 18, GREEN if snap.core == "verified" else MUTED)
            line(f"Vulkan-Frontend: {self._t(labels[snap.frontend])}", 48, GREEN if snap.frontend == "verified" else MUTED)
            line(f"Pi 5 / ARM64: {self._graphics_evidence(snap.target)} · DRM: {self._graphics_evidence(snap.drm)} · Vulkan-Loader: {self._graphics_evidence(snap.vulkan_loader)}", 78)
            free = "–" if snap.free_gib is None else f"{snap.free_gib:.1f} GiB"
            line(f"{self._t('Freier Speicher')}: {free} · {self._t('Build-Werkzeuge')}: {self._t('FEHLEN') if snap.missing else self._t('VORHANDEN')}", 108)
            if snap.missing and not snap.ready:
                line(f"{self._t('Fehlt: ')}{', '.join(snap.missing)}", 138, RED)
            elif snap.detail:
                line(self._t(snap.detail[0]), 138, RED)
            else:
                line(self._t("Vulkan-Nutzung wird erst im Spiel bestätigt."), 138, MUTED)
            if snap.missing and not snap.ready:
                line(self._t("Admin: Grafik-Build-Pakete einmalig installieren (siehe Anleitung)."), 164, MUTED)
            elif snap.ready:
                line(self._t("NOVA Graphics pro Spiel im Spielprofil ein- oder ausschalten."), 164, MUTED)
        else:
            line(self._t("Noch keine Grafikprüfung verfügbar."), 28, MUTED)
        if self.graphics_manager_busy:
            line(self._t(self.graphics_manager_message), 242, font=self.font_large)
            line(self._t("Kreis: Build abbrechen" if self.graphics_manager_busy == "build" else "Bitte warten …"), 330, BLUE_DARK)
            return
        self._draw_option_rows(panel, (
            ("NEU PRÜFEN", ""),
            ("GRAFIK KOMPONENTEN INSTALLIEREN", self._t("BEREIT" if snap and snap.can_build else "GEPRÜFT" if snap and snap.ready else "NICHT BEREIT")),
            ("LETZTE GRAFIK-SITZUNGEN", ""),
            ("ZURÜCK", ""),
        ), self.graphics_manager_selection, row_height=51, top_offset=201)
        line(self._t(self.graphics_manager_message), 426, BLUE_DARK)
        line(self._t("Keine automatische Installation oder Änderung von Spielprofilen."), 468, MUTED)

    def _graphics_evidence(self, value):
        return self._t("JA" if value is True else "NEIN" if value is False else "N/V")
