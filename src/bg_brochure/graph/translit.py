"""Best-effort Latin→Cyrillic transliteration for Bulgarian text.

Users sometimes type Bulgarian phonetically in Latin script (no Cyrillic
keyboard handy, or the informal "shlyokavitsa"/"maimunitsa" habit — e.g.
"trqbva mi kafe" for «трябва ми кафе»). This is intentionally best-effort:
imperfect decodes are expected. Callers must treat the result as
low-confidence and confirm with the user before acting on it — see the
confirm_product stage wired in graph/ui_hints.py — rather than relying on
this producing an exact transliteration.
"""

from __future__ import annotations

import re

# Longest-match-first digraphs (checked before single chars) — covers the
# common romanization style ("kafe", "mlyako", "hlyab", "chesyn").
_MULTI_CHAR: tuple[tuple[str, str], ...] = (
    ("sht", "щ"),
    ("sh", "ш"),
    ("ch", "ч"),
    ("zh", "ж"),
    ("ya", "я"),
    ("yu", "ю"),
    ("ts", "ц"),
    ("ia", "я"),
    ("iu", "ю"),
)

_SINGLE_CHAR: dict[str, str] = {
    "a": "а",
    "b": "б",
    "v": "в",
    "g": "г",
    "d": "д",
    "e": "е",
    "z": "з",
    "i": "и",
    "j": "й",
    "k": "к",
    "l": "л",
    "m": "м",
    "n": "н",
    "o": "о",
    "p": "п",
    "r": "р",
    "s": "с",
    "t": "т",
    "u": "у",
    "f": "ф",
    "h": "х",
    "c": "ц",
    # Informal "shlyokavitsa" substitutes with no clean digraph equivalent
    "q": "я",
    "y": "ъ",
    "w": "ъ",
    "x": "ь",
}

# Rare in genuine English text; a reasonably strong signal the input is
# Bulgarian typed in Latin script rather than an actual English word.
# "w"/"x" are deliberately excluded — both are common in real English
# ("where", "why", "want", "next", "fox") and caused false positives on
# plain English sentences. Bare "q" (English "q" is almost always "qu") and
# "sht" are much rarer collisions.
_STRONG_LATIN_BG_MARKERS = re.compile(r"q(?!u)|sht", re.IGNORECASE)

# Common English grocery/product words we must never mangle into gibberish.
_ENGLISH_ALLOWLIST = frozenset(
    {
        "milk",
        "coffee",
        "eggs",
        "egg",
        "bread",
        "rice",
        "cheese",
        "water",
        "wine",
        "beer",
        "sugar",
        "flour",
        "butter",
        "yogurt",
        "chicken",
        "tv",
        "laptop",
        "phone",
        "tablet",
        "cheapest",
        "price",
        "grocery",
        "shopping",
    }
)


def looks_latin_bulgarian(text: str) -> bool:
    """Heuristic: text is plausibly Bulgarian typed in Latin script.

    Deliberately conservative — a false negative just means no transliteration
    is attempted (safe, falls through to the normal pipeline); a false
    positive gets caught downstream by the confirm_product safety net.
    """
    stripped = text.strip()
    if not stripped or len(stripped) > 80:
        return False
    letters = [c for c in stripped if c.isalpha()]
    if len(letters) < 3:
        return False
    latin = sum(1 for c in letters if c.isascii())
    if latin / len(letters) < 0.9:
        return False  # mixed/Cyrillic text — leave alone
    tokens = re.findall(r"[a-zA-Z]+", stripped.lower())
    if tokens and all(tok in _ENGLISH_ALLOWLIST for tok in tokens):
        return False  # plain English grocery words — don't mangle
    return bool(_STRONG_LATIN_BG_MARKERS.search(stripped))


def transliterate_bg(text: str) -> str:
    """Best-effort Latin→Cyrillic conversion; non-letters pass through."""
    result: list[str] = []
    low = text.lower()
    length = len(low)
    i = 0
    while i < length:
        matched = False
        for span in (3, 2):
            if i + span > length:
                continue
            chunk = low[i : i + span]
            for pattern, cyr in _MULTI_CHAR:
                if len(pattern) == span and chunk == pattern:
                    result.append(cyr)
                    i += span
                    matched = True
                    break
            if matched:
                break
        if matched:
            continue
        ch = low[i]
        result.append(_SINGLE_CHAR.get(ch, text[i]))
        i += 1
    return "".join(result)
