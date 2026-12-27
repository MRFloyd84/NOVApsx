# SPDX-License-Identifier: GPL-3.0-only
"""First-run guidance. Completion is an acknowledgement, not certification."""
from __future__ import annotations
from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path
from .config import save_config


@dataclass(frozen=True)
class SetupPage:
    title: str
    lines: tuple[str, ...]
    action_label: str
    action: str


PAGES = (
    SetupPage('WILLKOMMEN BEI NOVAPSX', (
        'NovaPSX ist eine reine PlayStation-1-Plattform.',
        'BIOS, Spiele und private Musik sind nicht enthalten.',
        'Sprache wählen: Deutsch oder English.',
        'Steuerkreuz: Auswahl · X: bestätigen · Kreis: zurück.',
        'Zum ersten Koppeln USB-Kabel oder Tastatur verwenden.',
    ), 'SPRACHE / LANGUAGE', 'language'),
    SetupPage('CONTROLLER EINRICHTEN', (
        'Den gewünschten Controller Spieler 1 zuordnen.',
        'Alle Tasten mit der vorhandenen Zuordnung erfassen.',
        'Ein Gerät darf nicht gleichzeitig Spieler 1 und 2 steuern.',
        'Im Spiel beendet Select + Start die Sitzung.',
        'Bluetooth-Kopplung und Tastentest stehen im Controller-Menü.',
    ), 'CONTROLLER ÖFFNEN', 'controller'),
    SetupPage('BLUETOOTH-CONTROLLER KOPPELN', (
        'Kein USB-Funkadapter erforderlich: Bluetooth im Pi verwenden.',
        'Controller in den Pairing-Modus versetzen und suchen.',
        'Gerät auswählen, koppeln und danach Spieler 1 zuordnen.',
        'Zum ersten Koppeln USB-Kabel oder Tastatur verwenden.',
        'Bereits gekoppelte Geräte können erneut verbunden werden.',
    ), 'BLUETOOTH ÖFFNEN', 'bluetooth'),
    SetupPage('WLAN EINRICHTEN', (
        'WLAN ist optional; NovaPSX funktioniert auch ohne Netzwerk.',
        'Zuerst das tatsächliche WLAN-Land auswählen.',
        'Netzwerk suchen und Passwort am Bildschirm eingeben.',
        'WPA/WPA2-Personal und offene Netzwerke werden unterstützt.',
        'LAN kann ohne WLAN-Einrichtung verwendet werden.',
    ), 'WLAN ÖFFNEN', 'wifi'),
    SetupPage('SSH EINRICHTEN', (
        'SSH ist optional und zunächst ausgeschaltet.',
        'Eigenes Passwort mit mindestens 12 Zeichen festlegen.',
        'Das Passwort zur Bestätigung ein zweites Mal eingeben.',
        'SSH-Zugang: nova-admin; IP-Adresse wird angezeigt.',
        'SSH kann im Verbindungsmenü wieder ausgeschaltet werden.',
    ), 'SSH ÖFFNEN', 'ssh'),
    SetupPage('PS1-BIOS HINZUFÜGEN', (
        'Eigene BIOS-Dumps separat hinzufügen; keine Downloads enthalten.',
        'Die BIOS-Seite zeigt den tatsächlich verwendeten Ordner.',
        'PAL, NTSC-U und NTSC-J werden per Prüfsumme erkannt.',
        'Ein Dateiname allein beweist kein geeignetes BIOS.',
        'Fehlendes BIOS später ergänzen; Einrichtung darf weitergehen.',
    ), 'BIOS-STATUS ÖFFNEN', 'bios'),
    SetupPage('SPIELELAUFWERK VERBINDEN', (
        'USB-Laufwerk mit eigenen PS1-Spielen anschließen.',
        'CHD, CUE/BIN, ISO, IMG, PBP und M3U werden unterstützt.',
        'BIN-Tracks über CUE starten; Multi-Disc über eine Playlist.',
        'NovaPSX sucht Laufwerke automatisch; bei Bedarf neu einlesen.',
        'Ein vorhandenes Laufwerk nicht formatieren.',
    ), 'LAUFWERKE NEU EINLESEN', 'library'),
    SetupPage('MEMORY CARDS UND SICHERUNGEN', (
        'Memory Cards speichern im Spiel; Savestates sind separat.',
        'Das Memory-Card-Menü zeigt Dateien, Blöcke und Sicherungen.',
        'Vor Wiederherstellung ein Backup der aktuellen Karte erstellen.',
        'Ein Backup auf derselben SSD schützt nicht vor SSD-Ausfall.',
        'Regelmäßige Timer-Backups werden nicht automatisch eingerichtet.',
    ), 'MEMORY CARDS ÖFFNEN', 'memory'),
    SetupPage('BEREIT FÜR DAS NOVA-MENÜ', (
        'Start öffnet System: Audio, Grafik, Controller und Sprache.',
        'Cover, Spielprofile und Disc-Auswahl befinden sich im Game Room.',
        '720p und sichere PS1-Standards sind ein guter Ausgangspunkt.',
        'Intro und Menülogo gehören zum NovaPSX-Design.',
        'Abschluss bestätigt diese Hinweise, keine Hardwareprüfung.',
    ), 'AUDIO ÖFFNEN', 'audio'),
)


def needs_setup(config: dict) -> bool:
    setup = config.get('setup')
    return not isinstance(setup, dict) or setup.get('completed') is not True


def complete_setup(config: dict, path: Path) -> dict:
    candidate = deepcopy(config)
    if not isinstance(candidate.get('setup'), dict):
        candidate['setup'] = {}
    candidate.setdefault('setup', {}).update(completed=True, version=1)
    save_config(candidate, path)  # Atomic persistence; caller commits only on success.
    return candidate
