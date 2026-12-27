# SPDX-License-Identifier: GPL-3.0-only
"""PS1-inspired, controller-operated read-only memory-card browser drawing."""
from __future__ import annotations
import time
from .i18n import DisplayText
from .savegames import format_size

GRAY = (162, 165, 175)
DARK = (16, 17, 23)
WHITE = (247, 247, 250)
YELLOW = (247, 232, 48)
PURPLE = (139, 80, 232)


def draw_card_browser(app, width: int, height: int) -> None:
    pg, screen = app.pg, app.screen
    screen.fill((231, 232, 238))
    overview = getattr(app, "memory_overview", False)
    items = getattr(app, "memory_overview_items", ())
    page = getattr(app, "memory_page", 0)
    pages = max(1, (len(items) + 29) // 30)

    def rect(x, y, w, h):
        return pg.Rect(round(x * width / 960), round(y * height / 720),
                       round(w * width / 960), round(h * height / 720))

    def text(value, box, font=None, color=WHITE):
        font = font or app.font_small
        value = app._ellipsize(font, app._t(value), box.width - 10)
        surface = font.render(value, True, color)
        screen.blit(surface, surface.get_rect(center=box.center))

    def tile(box, color=GRAY):
        pg.draw.rect(screen, color, box)
        pg.draw.line(screen, (229, 232, 238), box.topleft, box.topright, 2)
        pg.draw.line(screen, (229, 232, 238), box.topleft, box.bottomleft, 2)
        pg.draw.line(screen, (69, 71, 81), box.bottomleft, box.bottomright, 3)
        pg.draw.line(screen, (69, 71, 81), box.topright, box.bottomright, 3)

    text("MEMORY CARD", rect(60, 57, 840, 40), app.font_title, (24, 33, 61))
    pg.draw.rect(screen, DARK, rect(60, 110, 840, 520))
    for row in range(9):
        for col in range(13):
            tile(rect(60 + col * 65, 110 + row * 57, 64, 56))
    for slot, x in enumerate((125, 645)):
        accent = (57, 207, 55) if slot == 0 else YELLOW
        header = rect(x, 168, 195, 54)
        pg.draw.rect(screen, DARK, header)
        text("SPIELSTÄNDE" if overview else "MEMORY CARD", rect(x, 170, 143, 24), app.font_tiny)
        text("ÜBERSICHT" if overview else "ANSICHT", rect(x, 194, 143, 25), app.font_small)
        pg.draw.rect(screen, accent, rect(x + 143, 168, 52, 54))
        text(str(slot + 1), rect(x + 143, 168, 52, 54), app.font_large)
        entry = app.memory_slots[slot]
        card = app.memory_card_views[slot]
        for index in range(15):
            row, col = divmod(index, 3)
            box = rect(x + col * 65, 225 + row * 57, 64, 56)
            pg.draw.rect(screen, DARK, box)
            selected = app.memory_focus == "grid" and app.memory_slot == slot and app.memory_block == index
            if selected:
                pg.draw.rect(screen, YELLOW, box, 3)
                size = min(box.width, box.height) // 4
                pg.draw.polygon(screen, PURPLE, [(box.right-3, box.bottom-3),
                                (box.right-size-3, box.bottom-size-3), (box.right-size-3, box.bottom-3)])
            item_index = page * 30 + slot * 15 + index
            item = items[item_index] if overview and item_index < len(items) else None
            block = item.block if overview and item else (card.blocks[index] if card and not overview else None)
            if block and block.icons:
                frames = block.icons
                period = 0.32 if len(frames) == 2 else 0.22
                pixels = frames[int(time.monotonic() / period) % len(frames)]
                icon = app.memory_icon_cache.get(pixels)
                if icon is None:
                    icon = pg.image.fromstring(pixels, (16, 16), "RGBA")
                    app.memory_icon_cache[pixels] = icon
                size = min(box.width, box.height) - 14
                image = pg.transform.scale(icon, (size, size))
                screen.blit(image, image.get_rect(center=box.center))
                if block.owner != block.number:
                    text("+", rect(x + col * 65 + 44, 225 + row * 57 + 35, 18, 18), app.font_tiny, YELLOW)
            elif block and block.state == "used":
                text("■", box, app.font_large, (175, 177, 190))
            elif block and block.state == "unknown":
                text("?", box, app.font_large, (250, 99, 79))
            elif overview and item:
                marker = "STATE" if item.status == "Savestate" else "LEER" if item.status == "Leere Karte" else "!"
                text(marker, box, app.font_tiny, (167, 175, 193))
            else:
                text(str(index + 1) if card and not overview else "—", box, app.font_tiny, (86, 89, 103))
        label = (f"SEITE {page + 1} / {pages}" if overview else DisplayText(entry.title) if entry else "KARTE WÄHLEN")
        text(label, rect(x - 15, 515, 225, 25), app.font_tiny, DARK)
        if overview:
            first = page * 30 + slot * 15
            label = f"{max(0, min(15, len(items) - first))} Einträge · {len(items)} insgesamt"
        elif card:
            label = f"{card.used} belegt · {card.free} frei"
            if card.issues:
                label += " · !"
        else:
            label = "Format nicht lesbar" if entry else "Keine Datei ausgewählt"
        text(label, rect(x - 25, 542, 245, 24), app.font_tiny, DARK)

    labels = (("ANSEHEN", "VORIGE SEITE", "NÄCHSTE SEITE", "ZURÜCK") if overview
              else ("KARTE WÄHLEN", "BACKUP", "WIEDERHERST.", "ZURÜCK"))
    for index, label in enumerate(labels):
        box = rect(385, 258 + index * 57, 190, 46)
        selected = app.memory_focus == "actions" and app.memory_button == index
        tile(box, (108, 111, 131) if selected else (154, 156, 170))
        pg.draw.line(screen, YELLOW if selected else (222, 223, 231), box.topleft, box.topright, 4)
        text(label, box, app.font_small)
        if selected:
            pg.draw.polygon(screen, PURPLE, [(box.right-4, box.bottom-4),
                            (box.right-21, box.bottom-21), (box.right-21, box.bottom-4)])

    pg.draw.rect(screen, DARK, rect(350, 500, 260, 64))
    text("BACKUP-ZIEL", rect(355, 501, 250, 18), app.font_tiny, (166, 171, 188))
    text(app._t(app.backup_label) if app.backup_label == "LOKALER SPEICHER" else DisplayText(app.backup_label), rect(355, 521, 250, 18), app.font_tiny)
    available = app.backup_free_space
    text(DisplayText(format_size(available) + app._t(" frei")) if available is not None else "Freier Speicher unbekannt",
         rect(355, 540, 250, 18), app.font_tiny, (166, 171, 188))

    detail = "Karte wählen: Memory Cards und Savestates durchsuchen"
    entry = app.memory_slots[app.memory_slot]
    card = app.memory_card_views[app.memory_slot]
    if overview:
        selected_index = page * 30 + app.memory_slot * 15 + app.memory_block
        item = items[selected_index] if selected_index < len(items) else None
        detail = DisplayText(item.entry.title + " · " +
                             (item.block.title if item.block else app._t(item.status))) if item else "Keine weiteren Einträge"
        if item and "warnung" in item.status.casefold():
            detail = DisplayText(app._t("WARNUNG") + " · " + detail)
    elif app.memory_focus == "grid":
        if card:
            block = card.blocks[app.memory_block]
            detail = DisplayText(block.title) if block.title else ("Freier Block" if block.state in {"free", "deleted"} else "Unbekannter Block")
            if block.chain:
                detail = DisplayText(app._t(detail) + " · " + str(len(block.chain)) + app._t(" Block/Blöcke"))
            if card.issues:
                detail = DisplayText(detail + " · " + app._t("WARNUNG: Kartenstruktur prüfen"))
        elif entry:
            detail = app.memory_card_errors[app.memory_slot]
        else:
            detail = "Keine Karte ausgewählt · Zur Mitte navigieren: KARTE WÄHLEN"
    pg.draw.rect(screen, DARK, rect(125, 576, 715, 45))
    text(detail, rect(135, 578, 695, 40), app.font_small)
    text("Steuerkreuz: Auswahl / Mitte · X: Aktionen · Kreis: zurück", rect(90, 632, 780, 24), app.font_small, (32, 39, 62))
    text("Backup / Wiederherstellen betrifft die ganze Datei · Ansicht verändert keine Karte", rect(65, 658, 830, 18), app.font_tiny, (76, 78, 88))
