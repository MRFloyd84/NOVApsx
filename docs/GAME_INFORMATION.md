# Spieleinfos, Cover und Erscheinungsjahre — v0.21.17

Alle gefundenen PS1-Spiele werden zur Zuordnung eingeplant. Dies ist keine Garantie,
dass jedes Spiel identifiziert wird: Unbekannte Titel und widersprüchliche Treffer
bleiben offen. Die Ersteinrichtung wurde in diesem Durchlauf nicht weiterentwickelt.

## Bedienung

- Die Bibliothek wird standardmäßig nach Erscheinungsjahr sortiert, innerhalb eines
  Jahres nach Titel. Unbekannte Jahre stehen am Ende. SELECT wechselt zwischen Jahr
  und Titel; mit Tastatur ist es Tab. Die Auswahl bleibt beim Umsortieren erhalten.
- Start → System → Spieleinfos & Jahre zeigt Fortschritt, Treffer, mehrdeutige Titel,
  offene Zuordnungen und die verbleibenden Cover-Aufträge. Dort kann die Suche erneut
  gestartet werden. Bearbeitete Einträge zählen Spieldateien einschließlich Varianten.
- Im Game Room öffnet Spieldetails die neuen Angaben: Jahr, genaues Datum soweit
  bekannt, Genre, Entwickler, Publisher, Spielerzahl, Region und Spielkennung.
- Angaben bearbeiten öffnet den bisherigen Editor; manuelle Felder erhalten Vorrang.
  Beschreibung lesen öffnet den vollständigen Text mit scrollbarer Controlleransicht.
- Cover und Daten werden im Menü nachgeladen. Während eines Spiels sperrt die
  bestehende Gameplay-Sperre neue Aufträge, unterbricht Datenbank-Downloads und wartet
  laufende Aufträge ab.

## Herkunft und Zuordnung

1. Vorhandene lokale gamelist.xml liefert Jahr, Datum, Entwickler, Publisher, Genre,
   Beschreibung, Spielerzahl und den Bildpfad. Relative Pfade werden der richtigen
   Spieldatei zugeordnet; gleiche Dateinamen in Unterordnern dürfen sich nicht mischen.
   Bei Spielerbereichen wie 1-2 wird die maximale Zahl übernommen.
2. Fehlende Angaben stammen aus der öffentlichen PS1-Datenbank von Libretro / PSX
   Data Center. Redump-Namen werden über ihre Spielkennungen mit deren Einträgen
   verbunden, damit beispielsweise deutsche Multi-Disc-Fassungen gefunden werden.
3. Zuordnung erfolgt über vorhandene Kennungen im Dateinamen oder normalisierten
   Titel mit Regionsprüfung. Widersprüchliche Fassungen bleiben mehrdeutig. Keine
   unscharfe Ähnlichkeitssuche, kein ROM-Hashing und kein Entpacken von CHD/PBP.
4. Ein Titel ohne Regions- oder Spielkennung verändert keine Emulatorregion. Für diese
   Fälle wird auch keine vermeintlich sichere Spielkennung oder regionales Datum
   eingetragen. Das Jahr stammt aus der übereinstimmenden/zugeordneten Datenbankfassung.
5. Vorhandene lokale/manuelle Werte bleiben erhalten. Alte nichtleere Angaben ohne
   Herkunftsnachweis werden vorsichtig ebenfalls behalten. Deshalb können einzelne
   alte Standardwerte (etwa Spielerzahl 1) zunächst erhalten bleiben. Im Editor ändern.
6. Datum und Jahr werden nicht gegeneinander überschrieben. Unbekannte Tageswerte
   werden nicht als 1. Januar erfunden. Ein unbekanntes Jahr ist kein Dateidatum.

Quellen:
- https://github.com/libretro/libretro-database
- https://raw.githubusercontent.com/libretro/libretro-database/master/metadat/developer/Sony%20-%20PlayStation.dat
- https://raw.githubusercontent.com/libretro/libretro-database/master/metadat/redump/Sony%20-%20PlayStation.dat
- https://github.com/libretro-thumbnails/Sony_-_PlayStation

## Cache und Grenzen

Die zwei PS1-Textdatenbanken werden gemeinsam für die Bibliothek geladen, danach aus
`metadata-cache` neben catalog.json gelesen. Die Daten selbst sind nicht im Quell-ZIP
enthalten. Ohne Netzwerk bleiben vorhandene Daten nutzbar. Nach Fehlern wartet die
Metadatensuche zehn Minuten oder bis zur manuellen erneuten Suche. Fehlgeschlagene
Aktualisierungen ersetzen keinen brauchbaren Cache.

Lokale Cover haben Vorrang. Anschließend lädt NovaPSX fehlende Bilder nacheinander
in den lokalen Cover-Cache. Neue Cache-Dateinamen berücksichtigen den Spielpfad,
damit gleichnamige Dateien auf verschiedenen Laufwerken nicht dieselbe neue Datei
überschreiben. Alte Coverdateinamen bleiben zur Kompatibilität lesbar. Coverfehler
werden in dieser Sitzung nicht endlos wiederholt; Erneut suchen erlaubt einen neuen
Versuch. Große Bibliotheken können längere Zeit und Datenverkehr benötigen.

Quellbeschreibungen können Englisch sein. Die Menütexte sind Deutsch/Englisch; es
findet keine automatische Übersetzung oder Erfindung von Beschreibungen statt.
Nicht enthaltene Homebrew-, Demo-, umbenannte oder unbekannte Titel können offen
bleiben. Das erste vollständige Ausfüllen benötigt Netzwerk. Nicht jede Fassung hat
in den Quellen ein Cover oder vollständige Daten. Die Quelle kann Fehler enthalten.

Die tatsächliche Trefferquote auf deiner SSD ist noch nicht erhoben. Es wurden keine
Spiele auf deinem Pi geprüft. ROMs, BIOS, Speicherstände und Controller-Mappings
werden für diese Funktion nicht verändert.

## Befehle für später

Auf dem Laptop entpacken:

```sh
unzip -q ~/Downloads/NovaPSX-v0.21.17-public.zip -d ~/novapsx-development-02117
```

Für ein frisches Image: siehe PI_IMAGE.md. Für ein bestehendes Pi-System: ZIP per
scp mit dessen tatsächlicher IP und eigenem SSH-Benutzer übertragen; danach auf dem
Pi entpacken und `sudo bash scripts/install-debian.sh` im Paketverzeichnis ausführen.
Das Administratorkonto/IP des aktuell gestarteten Systems wurde hier nicht geprüft.
Der Installer gehört nicht auf den Laptop.

Wenn die Hardwareprüfung später beginnt: auf dem Pi Netzverbindung herstellen,
Suche abschließen lassen, regionale Fassungen und eine Multi-Disc-Playlist prüfen,
Cover prüfen, SELECT-Sortierung und manuelle Änderung testen. Danach ein Spiel
starten und bestätigen, dass keine Metadaten-/Cover-Aufträge im Gameplay laufen.

## Vollständiger Abgleich ab v0.21.18

Einstellungen → Spieleinfos & Jahre → **Alle Spiele abgleichen** durchsucht die Laufwerke erneut und aktualisiert danach die Online-Daten für alle Spiele. Fehlende Cover werden erneut versucht. Auch bei deaktivierter automatischer Suche möglich; vorhandene Cover und manuelle Angaben bleiben erhalten. Uneindeutige oder fehlende Datenbankeinträge werden nicht geraten.
