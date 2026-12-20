"""Person names without a model: titles, honorifics, role labels, first-name lists."""
from __future__ import annotations

import re

from ..model import Cat, Mention
from ..text import CAPWORD, LO, UP
from . import namedata as nd
from .inflect import base_candidates, forms

I = re.IGNORECASE
NAMEWORD = rf"(?:{CAPWORD}|[{UP}]{{2,}}(?:-[{UP}]{{2,}})?)"   # Novák, Nováková-Horváthová, NOVÁK
PARTICLE = r"(?:von|van|der|de|di|da|du|la|le|zu|ten|ter|del|della|dos|das)"
# 1 to 3 name words, optionally with particles and a middle initial ("Boris A. Novak")
NAME_SEQ = rf"{NAMEWORD}(?:[ \t](?:{PARTICLE} )?(?:[{UP}]\. )?{NAMEWORD}){{0,2}}"

_TITLE_ALT = "|".join(re.escape(t) for t in sorted(nd.TITLES, key=len, reverse=True))
TITLE_RE = re.compile(rf"(?<![\w.])(?:(?:{_TITLE_ALT})\.? ?,? ?)+(?P<name>{NAME_SEQ})")
_HON_ALT = "|".join(re.escape(h) for h in sorted(nd.HONORIFICS, key=len, reverse=True))
HON_RE = re.compile(rf"(?<![\w])(?:{_HON_ALT})\.?[ \t]+(?:(?:{_TITLE_ALT})\. ?)*(?P<name>{NAME_SEQ})")
_ROLE_ALT = "|".join(re.escape(r) for r in sorted(nd.ROLE_WORDS, key=len, reverse=True))
ROLE_RE = re.compile(
    rf"(?<![\w])(?:{_ROLE_ALT})(?: ?\(\w+\))? ?(?:č\. ?\d ?)?:\s*(?:(?:{_TITLE_ALT})\. ?)*(?P<name>{NAME_SEQ})"
)
MAIDEN_RE = re.compile(rf"(?<![\w])(?:rod\.|rodená|rodný|roz\.|rozená|geb\.|geborene|née|né) +(?P<name>{NAMEWORD})")
COMPANY_AFTER = re.compile(rf"\s*,?\s*{nd.COMPANY_SUFFIX}")
TOKEN_RE = re.compile(rf"[{UP}{LO}][{UP}{LO}'’-]*")

# Index: every form of every known first name -> base
MALE = set(nd._words(nd.FIRST_SK_CZ_MALE))
FEMALE = set(nd._words(nd.FIRST_SK_CZ_FEMALE))
# A name in its own nominative wins over the same string as a case form of another name
# ("Mária" is Mária, not the genitive of Mário).
FIRST_FORMS: dict[str, str] = {_n: _n for _n in nd.FIRST_NAMES}
for _n in nd.FIRST_NAMES:
    for _f in forms(_n):
        FIRST_FORMS.setdefault(_f, _n)
SURNAME_FORMS: dict[str, str] = {_n: _n for _n in nd.SURNAMES}
for _n in nd.SURNAMES:
    for _f in forms(_n):
        SURNAME_FORMS.setdefault(_f, _n)
    if not _n.endswith(("á", "ý", "í")):
        for _f in forms(_n + "ová"):
            SURNAME_FORMS.setdefault(_f, _n + "ová")


def is_first_name(tok: str) -> bool:
    return tok in FIRST_FORMS or tok.capitalize() in FIRST_FORMS and tok.isupper()


def first_base(tok: str) -> str | None:
    t = tok if tok in FIRST_FORMS else tok.capitalize()
    return FIRST_FORMS.get(t)


def _clean_name(s: str) -> str:
    s = re.sub(r"\s+", " ", s).strip(" ,.;:")
    # drop trailing stop words picked up by greedy matching
    toks = s.split(" ")
    while toks and (toks[-1] in nd.STOP_CAP or toks[-1].rstrip(".") in nd.STOP_CAP):
        toks.pop()
    while toks and (toks[0] in nd.STOP_CAP):
        toks.pop(0)
    return " ".join(toks)


def _mention(text: str, m: re.Match, source: str, conf: str = "high", reason: str = "") -> Mention | None:
    s, e = m.start("name"), m.end("name")
    raw = text[s:e]
    name = _clean_name(raw)
    if not name or len(name) < 2:
        return None
    s = s + raw.find(name)
    e = s + len(name)
    if COMPANY_AFTER.match(text, e):
        return None
    return Mention(s, e, Cat.PERSON, source, conf, reason=reason)


def detect_persons(text: str) -> list[Mention]:
    out: list[Mention] = []
    for rx, src in ((TITLE_RE, "title"), (HON_RE, "honorific"), (ROLE_RE, "role")):
        for m in rx.finditer(text):
            mm = _mention(text, m, src)
            if mm:
                out.append(mm)
    for m in MAIDEN_RE.finditer(text):
        name = m.group("name")
        if name not in nd.STOP_CAP:
            out.append(Mention(m.start("name"), m.end("name"), Cat.PERSON, "maiden", label_base="RODNÉ PRIEZVISKO"))

    # first name + surname / surname + first name
    toks = [(t.group(0), t.start(), t.end()) for t in TOKEN_RE.finditer(text)]
    for i, (tok, s, e) in enumerate(toks):
        if not tok[0].isupper() or not is_first_name(tok):
            continue
        nxt = toks[i + 1] if i + 1 < len(toks) else None
        prv = toks[i - 1] if i > 0 else None
        gap_next = text[e:nxt[1]] if nxt else ""
        gap_prev = text[prv[2]:s] if prv else ""
        prev_is_surname = bool(prv and prv[0][0].isupper() and prv[0] not in nd.STOP_CAP and prv[0] not in nd.ROLE_WORDS
                               and re.fullmatch(r"[ \t]{1,3}", gap_prev) and not is_first_name(prv[0])
                               and (prv[0] in SURNAME_FORMS or prv[0].isupper() or _looks_like_surname(prv[0])))
        if prev_is_surname and nxt and is_first_name(nxt[0]):
            out.append(Mention(prv[1], e, Cat.PERSON, "gazetteer"))      # "NOVÁK Ján  Mária ..." -> "NOVÁK Ján"
            continue
        if nxt and nxt[0][0].isupper() and nxt[0] not in nd.STOP_CAP and re.fullmatch(r"[ \t]{1,3}", gap_next):
            end = nxt[2]
            # a second surname or double first name: "Mária Terézia Nováková"
            if i + 2 < len(toks):
                n2 = toks[i + 2]
                if n2[0][0].isupper() and n2[0] not in nd.STOP_CAP and re.fullmatch(r"[ \t]{1,2}", text[nxt[2]:n2[1]]) \
                        and (is_first_name(nxt[0]) or n2[0] in SURNAME_FORMS):
                    end = n2[2]
            if COMPANY_AFTER.match(text, end):
                continue
            out.append(Mention(s, end, Cat.PERSON, "gazetteer"))
        elif prev_is_surname:
            out.append(Mention(prv[1], e, Cat.PERSON, "gazetteer"))
    # well-known surname alone (Novák, Horváthová): flag for review
    for tok, s, e in toks:
        if tok in SURNAME_FORMS and tok not in nd.STOP_CAP:
            out.append(Mention(s, e, Cat.PERSON, "surname", "check", reason="Časté priezvisko bez mena"))
    return out


_SURNAME_END = re.compile(r"(?:ová|ská|cká|ný|ský|cký|ák|ík|ek|ec|ič|ovič|čík|ár|ál|ár|ka|ko|ík|ský|ner|mann|er|son|ová|ich|ski|sky)$")


def _looks_like_surname(tok: str) -> bool:
    return bool(_SURNAME_END.search(tok)) and len(tok) >= 4


def person_parts(name: str) -> tuple[set[str], set[str]]:
    """Split a person string into (first-name bases, surname tokens)."""
    first, sur = set(), set()
    toks = [t for t in re.split(r"[\s,]+", name) if t and t[0].isalpha() and not t.endswith(".")]
    for t in toks:
        t2 = t if not t.isupper() else t.capitalize()
        fb = first_base(t2)
        if fb and len(toks) > 1:
            first.add(fb)
        else:
            sur.add(t2)
    if not sur and toks:
        last = toks[-1] if not toks[-1].isupper() else toks[-1].capitalize()
        sur = {last}
        first.discard(first_base(last) or "")
    return first, sur


def surname_key(token: str) -> set[str]:
    """Candidate base forms used to group surname mentions (Nováka -> Novák)."""
    return base_candidates(token)


def gender_ok(first: str, surname: str) -> bool:
    """Slovak/Czech: a female surname (-ová, -á) does not go with a clearly male first name and vice versa."""
    fem_sur = surname.lower().endswith("á")
    if fem_sur and first in MALE and first not in FEMALE:
        return False
    if not fem_sur and surname.lower().endswith(("ý", "ák", "ík", "ek", "ec", "ič")) and first in FEMALE and first not in MALE:
        return False
    return True
