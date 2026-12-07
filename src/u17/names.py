"""Name normalization shared by transforms and player resolution."""

from __future__ import annotations

import re
import unicodedata

NATION_ALIASES = {
    "cote d'ivoire": "ivory coast",
    "côte d'ivoire": "ivory coast",
    "republic of ireland": "ireland",
    "korea republic": "south korea",
    "korea, south": "south korea",
    "republic of korea": "south korea",
    "korea dpr": "north korea",
    "united states": "usa",
    "united states of america": "usa",
    "turkiye": "turkey",
    "ir iran": "iran",
    "china pr": "china",
    "czechia": "czech republic",
    "cabo verde": "cape verde",
    "dr congo": "congo dr",
    "dominican rep.": "dominican republic",
    "bosnia-herzegovina": "bosnia and herzegovina",
    "central african rep.": "central african republic",
}


# Letters that NFKD does not decompose into base letter + combining mark.
_SPECIAL = str.maketrans({"đ": "dj", "Đ": "Dj", "ð": "d", "Ð": "D", "ø": "o", "Ø": "O", "ł": "l", "Ł": "L",
                          "ß": "ss", "æ": "ae", "Æ": "Ae", "œ": "oe", "Œ": "Oe", "ı": "i", "þ": "th", "Þ": "Th"})


def strip_accents(s: str) -> str:
    s = s.translate(_SPECIAL)
    return "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))


def nation_key(name: str | None) -> str | None:
    if not name:
        return None
    s = strip_accents(name).lower().strip()
    s = re.sub(r"\s+u\d{2}(/u\d{2})?$", "", s).strip()
    s = s.replace("’", "'")
    return NATION_ALIASES.get(s, s)


def person_key(name: str | None) -> str:
    """Lowercase, no accents, no punctuation; tokens kept in order."""
    if not name:
        return ""
    s = strip_accents(name).lower()
    s = re.sub(r"[\-'’.]", " ", s)
    s = re.sub(r"[^a-z0-9 ]", "", s)
    return re.sub(r"\s+", " ", s).strip()
