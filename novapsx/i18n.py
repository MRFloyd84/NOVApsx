# SPDX-License-Identifier: GPL-3.0-only
"""Menu translation without changing stored profiles or emulator option values.

Translations happen before measuring text. Source templates preserve interpolated
paths and game names; only fields explicitly marked as labels are translated.
"""
from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path


class DisplayText(str):
    """Already prepared display text (including unmodified game titles)."""


def normalize_language(value: object) -> str:
    return "en" if str(value).lower() == "en" else "de"


class Translator:
    def __init__(self, language: str):
        self.language = normalize_language(language)
        self.messages = {}
        self.templates = []
        self.prefixes = []
        if self.language == "en":
            data = json.loads((Path(__file__).parent / "translations" / "en.json").read_text(encoding="utf-8"))
            self.messages = data["messages"]
            self.prefixes = sorted((key for key in self.messages if len(key) > 8 and key.endswith(": ")), key=len, reverse=True)
            self.templates = [(re.compile(item["pattern"], re.DOTALL), item) for item in data["templates"]]

    @lru_cache(maxsize=1024, typed=True)
    def translate(self, text: str) -> str:
        if self.language == "de" or isinstance(text, DisplayText):
            return text
        if text in self.messages:
            return self.messages[text]
        for regex, item in self.templates:
            match = regex.fullmatch(text)
            if match:
                fields = match.groups()
                translated_fields = item.get("translate_fields", [])
                return "".join(
                    part if isinstance(part, str) else
                    (self.translate(fields[part["field"]])
                     if part["field"] in translated_fields else fields[part["field"]])
                    for part in item["parts"]
                )
        for prefix in self.prefixes:
            if text.startswith(prefix):
                return self.messages[prefix] + text[len(prefix):]
        # Warnings and option summaries are composed of independent labels.
        if " · " in text:
            return " · ".join(self.messages.get(part, part) for part in text.split(" · "))
        return text


@lru_cache(maxsize=2)
def translator(language: str) -> Translator:
    return Translator(language)
