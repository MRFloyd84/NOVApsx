# SPDX-License-Identifier: GPL-3.0-only
from __future__ import annotations

import datetime
import queue

from .maintenance import (ISSUES, STATUSES, PRESETS, collect_snapshot, export_snapshot,
                          game_sessions, save_compatibility, compatibility_assessment, compatibility_display)
from .catalog import game_key
from .i18n import DisplayText

MAINTENANCE_STATES = {"maintenance", "compatibility", "compat_note", "session_compare", "preset_confirm"}


def _cycle(values, current, step=1):
    return values[(values.index(current) + step) % len(values)] if current in values else values[0]


def _number(value, suffix=""):
    return "N/V" if value is None else f"{value:g}{suffix}"


def _date(value):
    if value is None:
        return "N/V"
    try:
        return datetime.datetime.fromtimestamp(value).strftime("%d.%m.%Y %H:%M")
    except (OSError, OverflowError, ValueError):
        return "N/V"


class MaintenanceMixin:
    def _init_maintenance(self):
        self.maintenance_selection = 0
        self.maintenance_snapshot = None
        self.maintenance_busy = False
        self.maintenance_results = queue.SimpleQueue()
        self.compat_selection = 0
        self.compat_preset = "ORIGINALGETREU"
        self.compat_note = ""
        self.compare_index = 0
        self.compare_sessions = []

    def _open_maintenance(self):
        self.state = "maintenance"
        self.maintenance_selection = 0
        self._refresh_maintenance()

    def _refresh_maintenance(self):
        if self.maintenance_busy:
            return
        self.maintenance_busy = True
        drives = tuple(self.drives)
        controller_count = len(self.joysticks)
        settings = dict(self.config.get("emulator", {}))
        def worker():
            try:
                self.maintenance_results.put((collect_snapshot(drives, controller_count, settings), None))
            except Exception:
                self.maintenance_results.put((None, "Diagnose nicht verfügbar"))
        if not self._start_background_task("maintenance", worker):
            self.maintenance_busy = False
            self.error = "Diagnose nicht verfügbar"

    def _maintenance_tick(self):
        try:
            snapshot, error = self.maintenance_results.get_nowait()
        except queue.Empty:
            return
        self.maintenance_busy = False
        self.maintenance_snapshot = snapshot
        if error and self.state == "maintenance":
            self.error = error

    def _compat_rating(self, game):
        # The catalog retains at most 500 entries. Recalculate only when the
        # session list or its newest entry changes, not at every rendered frame.
        entries = self.catalog.data.get("sessions", [])
        key = (game_key(game), id(entries), len(entries), id(entries[-1]) if entries else None)
        if getattr(self, "_compat_cache_key", None) != key:
            self._compat_cache = compatibility_assessment(self.catalog, game)
            self._compat_cache_key = key
        return self._compat_cache

    def _compat_label(self, game):
        status, source = compatibility_display(self.catalog.record(game), self._compat_rating(game))
        return f"{self._t(status)} · {self._t(source)}"

    def _open_compatibility(self):
        self.compat_selection = 0
        self.state = "compatibility"

    def _maintenance_move(self, dx, dy):
        delta = dy or dx
        if not delta:
            return
        if self.state == "maintenance":
            self.maintenance_selection = (self.maintenance_selection + delta) % 3
        elif self.state == "compatibility":
            if dx and self.compat_selection == 3:
                self.compat_preset = _cycle(tuple(PRESETS), self.compat_preset, dx)
            else:
                self.compat_selection = (self.compat_selection + delta) % 6
        elif self.state == "preset_confirm":
            self.compat_selection = (self.compat_selection + delta) % 2
        elif self.state == "session_compare":
            self.compare_index = max(0, min(len(self.compare_sessions)-1, self.compare_index + delta))

    def _maintenance_confirm(self):
        try:
            if self.state == "maintenance":
                if self.maintenance_selection == 0:
                    self._refresh_maintenance()
                elif self.maintenance_selection == 1 and self.maintenance_snapshot and not self.maintenance_busy:
                    path = export_snapshot(self.catalog.path.parent, self.maintenance_snapshot)
                    self.status = f"Diagnose gespeichert: {path.name}"
                elif self.maintenance_selection == 2:
                    self.state = "hub"
                return
            if self.state == "session_compare":
                self.state = "compatibility"
                return
            game = self.room_game
            if game is None:
                self.state = "games"
                return
            info = self.catalog.record(game).get("compatibility", {})
            if self.state == "preset_confirm":
                if self.compat_selection == 0:
                    save_compatibility(self.catalog, game, preset=self.compat_preset)
                    self.status = "Spielprofil gespeichert"
                self.compat_selection = 3
                self.state = "compatibility"
            elif self.state == "compat_note":
                save_compatibility(self.catalog, game, note=self.compat_note)
                self.state = "compatibility"
                self.status = "Notiz gespeichert"
            elif self.compat_selection == 0:
                save_compatibility(self.catalog, game, status=_cycle(STATUSES, info.get("status", "AUTO")))
            elif self.compat_selection == 1:
                save_compatibility(self.catalog, game, issue=_cycle(ISSUES, info.get("issue", "KEINE")))
            elif self.compat_selection == 2:
                self.compat_note = str(info.get("note", ""))[:240]
                self.state = "compat_note"
            elif self.compat_selection == 3:
                self.compat_selection = 1  # cancel preselected
                self.state = "preset_confirm"
            elif self.compat_selection == 4:
                self.compare_sessions = game_sessions(self.catalog, game)
                self.compare_index = 0
                self.state = "session_compare"
            else:
                self.state = "gameroom"
        except (OSError, RuntimeError, ValueError) as exc:
            self.error = str(exc)

    def _maintenance_note_key(self, event):
        if self.state != "compat_note":
            return False
        if event.key == self.pg.K_RETURN:
            self._maintenance_confirm()
        elif event.key == self.pg.K_ESCAPE:
            self._maintenance_back()
        elif event.key == self.pg.K_BACKSPACE:
            self.compat_note = self.compat_note[:-1]
        elif getattr(event, "unicode", "").isprintable():
            self.compat_note = (self.compat_note + event.unicode)[:240]
        return True

    def _maintenance_back(self):
        if self.state == "maintenance":
            self.state = "hub"
        elif self.state in {"compat_note", "preset_confirm", "session_compare"}:
            if self.state == "preset_confirm":
                self.compat_selection = 3
            self.state = "compatibility"
        else:
            self.state = "gameroom"
        return True

    def _draw_maintenance(self):
        from .ui import BLUE_DARK, MUTED, TEXT
        titles = {"maintenance": "WARTUNGSZENTRALE", "compatibility": "KOMPATIBILITÄT",
                  "compat_note": "SPIELNOTIZ", "preset_confirm": "PROFIL ANWENDEN",
                  "session_compare": "SITZUNGSVERGLEICH"}
        self.screen.blit(self.font_title.render(self._t(titles[self.state]), True, BLUE_DARK), (80, 52))
        panel = self.pg.Rect(80, 145, 800, 490)
        self._panel(panel)
        if self.state == "maintenance":
            snapshot = self.maintenance_snapshot or {}
            health = snapshot.get("health", {})
            backups = snapshot.get("backups", {})
            services = snapshot.get("services", {})
            timer = services.get("novapsx-backup.timer", {})
            backup = services.get("novapsx-backup.service", {})
            result = backup.get("Result") if backup.get("ExecMainExitTimestamp") else None
            if result and result != "success":
                result = "FEHLER"
            elif result == "success":
                result = "ERFOLGREICH"
            elif backup.get("LoadState") == "not-found":
                result = "NICHT INSTALLIERT"
            else:
                result = "N/V"
            age = backups.get("age_hours")
            archive_detail = _date(backups.get("latest_epoch"))
            if snapshot and backups.get("latest_epoch") is None:
                archive_detail = self._t("KEIN ARCHIV GEFUNDEN")
            if backups.get("scan_complete") is False:
                archive_detail += " · " + self._t("TEILPRÜFUNG")
            if age is not None and age >= 24:
                archive_detail += " · " + self._t("ÄLTER ALS 24 H")
            rows = (
                ("CPU / RAM", f"{_number(health.get('temperature_c'), ' °C')} / {_number(health.get('memory_percent'), ' %')}"),
                ("SPEICHER BELEGT", _number(health.get("disk_percent"), " %")),
                ("PI DROSSELUNG", "N/V" if health.get("throttled_raw") is None else f"0x{health['throttled_raw']:x}"),
                ("CONTROLLER / LAUFWERKE", f"{snapshot.get('controller_count', '—')} / {snapshot.get('mounted_drives', '—')}"),
                ("NOVA-DIENST", services.get("novapsx.service", {}).get("ActiveState", "N/V")),
                ("EMULATOREN", f"RetroArch {'✓' if snapshot.get('retroarch_available') else '—'} / DuckStation {'✓' if snapshot.get('duckstation_available') else '—'}"),
                ("BACKUP-DIENST / TIMER", f"{self._t(result)} / {timer.get('ActiveState', 'N/V')}"),
                ("LETZTES BACKUPARCHIV", archive_detail),
            )
            self._draw_info_rows(panel, rows, row_step=33, start_offset=12)
            buttons = (("AKTUALISIEREN", "LÄUFT …" if self.maintenance_busy else ""),
                       ("DIAGNOSE EXPORTIEREN", "JSON · LOKAL"), ("ZURÜCK", ""))
            self._draw_option_rows(panel, buttons, self.maintenance_selection, row_height=55, top_offset=296)
            self.screen.blit(self.font_small.render(self._t("Archiv vorhanden ≠ Inhalt geprüft"), True, MUTED), (110, 612))
        elif self.state == "compatibility":
            game = self.room_game
            if game is None:
                return
            info = self.catalog.record(game).get("compatibility", {})
            self.screen.blit(self.font_small.render(self._ellipsize(self.font_small, game.title, 730), True, MUTED), (110, 164))
            assessment = self._compat_rating(game)
            manual = info.get("status", "AUTO")
            choices = (("KOMPATIBILITÄTSSTATUS", self._compat_label(game)),
                       ("BEOBACHTUNG", info.get("issue", "KEINE")),
                       ("SPIELNOTIZ", DisplayText(str(info.get("note", "")) or "—")),
                       ("GRAFIKPROFIL ANWENDEN", self.compat_preset),
                       ("SITZUNGSVERGLEICH", "LETZTE 20 SITZUNGEN"), ("ZURÜCK", ""))
            self._draw_option_rows(panel, choices, self.compat_selection, row_height=55, top_offset=48)
            summary = (f"{self._t('AUTOMATISCHE BEWERTUNG')}: {self._t(assessment['status'])} · "
                       f"{assessment['successes']} {self._t('SITZUNGEN')} / {assessment['seconds']//60} min")
            self.screen.blit(self.font_small.render(self._ellipsize(self.font_small, summary, 730), True, MUTED), (110, 535))
            mode = f"{self._t('BEWERTUNGSMODUS')}: {self._t(manual)} · {self._t('X: Status wechseln')}"
            self.screen.blit(self.font_small.render(self._ellipsize(self.font_small, mode, 730), True, MUTED), (110, 563))
            self.screen.blit(self.font_small.render(self._t("Links/Rechts: Profil wählen · X: bestätigen"), True, MUTED), (110, 606))
        elif self.state == "compat_note":
            self.screen.blit(self.font.render(self._t("Tastatur: Text eingeben · Enter: speichern"), True, TEXT), (110, 176))
            remaining = self.compat_note
            y = 235
            while remaining and y < 510:
                line = self._ellipsize(self.font, remaining, 710)
                if line.endswith("…"):
                    line = line[:-1]
                if not line:
                    break
                self.screen.blit(self.font.render(line, True, TEXT), (110, y))
                remaining = remaining[len(line):]
                y += 38
            self.screen.blit(self.font_small.render(self._t("Kreis/Escape: abbrechen"), True, MUTED), (110, 600))
        elif self.state == "preset_confirm":
            rows = (("PROFIL ANWENDEN", self.compat_preset), ("ABBRECHEN", ""))
            self._draw_option_rows(panel, rows, self.compat_selection, row_height=75, top_offset=95)
            self.screen.blit(self.font_small.render(self._t("Nur Grafikoptionen dieses Spiels werden ersetzt."), True, MUTED), (110, 550))
        else:
            sessions = self.compare_sessions
            if not sessions:
                self.screen.blit(self.font.render(self._t("KEINE SITZUNGSDATEN"), True, TEXT), (110, 200))
                return
            current = sessions[self.compare_index]
            prior = sessions[self.compare_index + 1] if self.compare_index + 1 < len(sessions) else {}
            fields = (
                ("CPU Ø", "average_cpu_percent", " %"), ("RAM MAX", "peak_rss_mb", " MB"),
                ("TEMPERATUR MAX", "peak_temperature_c", " °C"), ("FPS", "fps", ""),
                ("FRAMEZEIT", "frame_ms", " ms"), ("AUDIOFEHLER", "audio_error_count", ""),
                ("VORBEREITUNG", "emulator_prepare_seconds", " s"), ("MENÜ-RÜCKKEHR", "menu_restore_seconds", " s"),
                ("MESSPUNKTE", "sample_count", ""), ("EXIT-CODE", "exit_code", ""),
            )
            self.screen.blit(self.font_small.render(f"{self.compare_index+1}/{len(sessions)} · {_date(current['started'])}  |  {_date(prior.get('started'))}", True, BLUE_DARK), (110, 160))
            self._draw_info_rows(panel, tuple((label, f"{_number(current.get(k), unit)}  |  {_number(prior.get(k), unit)}") for label,k,unit in fields), row_step=36, start_offset=52)
            settings = current.get("settings") or {}
            if isinstance(settings, dict):
                desc = f"{settings.get('backend','—')} / {settings.get('core') or '—'} · {settings.get('internal_resolution','—')} · {settings.get('ps1_region','—')}"
                self.screen.blit(self.font_small.render(self._ellipsize(self.font_small, desc, 730), True, MUTED), (110, 582))
            self.screen.blit(self.font_small.render(self._t("Links/Rechts: ältere/neuere Sitzung · N/V: nicht gemessen"), True, MUTED), (110, 606))
