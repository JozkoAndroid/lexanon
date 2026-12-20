"""Text helpers: normalization, folding, boundaries."""
from __future__ import annotations

import re
import unicodedata

UP = "A-ZÁÄČĎÉĚÍĹĽŇÓÔŘŔŠŤÚŮÝŽÖÜẞ"
LO = "a-záäčďéěíĺľňóôřŕšťúůýžöüß"
WORD = f"[{UP}{LO}]"
CAPWORD = f"[{UP}][{LO}]+(?:[-'’][{UP}]?[{LO}]+)?"

_SPACE_RE = re.compile(r"[\u00a0\u2007\u202f\u2009\u200a\u3000]")
_SOFT_RE = re.compile(r"[\u00ad\u200b\u200c\u200d\ufeff]")
_LIG = {"\ufb00": "ff", "\ufb01": "fi", "\ufb02": "fl", "\ufb03": "ffi", "\ufb04": "ffl", "\ufb05": "st", "\ufb06": "st"}
_DASH_RE = re.compile(r"[\u2010\u2011\u2012\u2013\u2212]")


def clean(s: str) -> str:
    """NFC, unify exotic spaces/dashes, drop soft hyphens and zero-width chars.

    Keeps string length stable is NOT guaranteed; use clean_char for per-char mapping.
    """
    s = unicodedata.normalize("NFC", s)
    s = _SOFT_RE.sub("", s)
    s = _SPACE_RE.sub(" ", s)
    s = _DASH_RE.sub("-", s)
    for k, v in _LIG.items():
        s = s.replace(k, v)
    return s


def clean_char(c: str) -> str:
    """Per-character normalization that keeps a 1:1 length mapping (or '' to drop)."""
    if _SOFT_RE.match(c):
        return ""
    if _SPACE_RE.match(c):
        return " "
    if _DASH_RE.match(c):
        return "-"
    if c in _LIG:
        return _LIG[c][0]  # keep 1 char; ligatures are rare inside names
    return unicodedata.normalize("NFC", c)


def fold(s: str) -> str:
    """Lowercase without diacritics, for tolerant comparisons."""
    s = unicodedata.normalize("NFKD", s)
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    return s.replace("ß", "ss").lower()


def strip_diacritics(s: str) -> str:
    s = unicodedata.normalize("NFKD", s)
    return unicodedata.normalize("NFC", "".join(ch for ch in s if not unicodedata.combining(ch)))


def norm_ws(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip()


def digits(s: str) -> str:
    return re.sub(r"\D", "", s)


def is_cap(token: str) -> bool:
    return bool(token) and token[0].isupper() and any(c.islower() for c in token[1:]) if len(token) > 1 else token.isupper()


def bounded(pattern: str) -> str:
    """Wrap a regex so it matches only as a whole word/number."""
    return rf"(?<![\w]){pattern}(?![\w])"


def flex_literal(s: str) -> str:
    """Regex for a literal where any whitespace run may be any whitespace run."""
    parts = re.split(r"\s+", s.strip())
    return r"\s+".join(re.escape(p) for p in parts if p)


def flex_number(s: str) -> str:
    """Regex for an alphanumeric ID allowing spaces, dots, slashes, dashes between characters."""
    chars = [c for c in s if c.isalnum()]
    return r"[\s./-]{0,2}".join(re.escape(c) for c in chars)
