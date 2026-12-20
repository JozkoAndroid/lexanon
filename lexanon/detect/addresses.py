"""Street-level addresses (SK, CZ, DE, AT, EN).

A town alone is kept (the AI needs to know the jurisdiction); anything that
narrows down to a street or a postal code is removed.
"""
from __future__ import annotations

import re

from ..model import Cat, Mention
from ..text import LO, UP

I = re.IGNORECASE
CW = rf"[{UP}][{LO}]+"
# Town: one to four capitalized words with small connectors, or "Praha 2", "Bratislava - Staré Mesto"
TOWN = (rf"{CW}(?:(?: (?:nad|pod|pri|u|na|v|am|an der|im|bei|ob|upon|on) | | ?- ?){CW}){{0,3}}"
        rf"(?: \d{{1,2}}(?![\d/]))?")
PSC_SKCZ = r"(?<![\d,.])\d{3}\s?\d{2}(?![\d,.])"
PLZ_DE = r"(?<![\d,.])(?:D-|A-|CH-)?\d{4,5}(?![\d,.])"
UK_POST = r"[A-Z]{1,2}\d[A-Z\d]?\s*\d[A-Z]{2}"
UK_POST_RE = re.compile(rf"(?<![\w-]){UK_POST}(?![\w-])")
NOT_TOWN = re.compile(r"^(?:EUR|Euro|Eur|Kč|CZK|USD|Sk|Ks|Kusov|Ks\.|ks|m2|m²|ha|km|kg|rokov|dní|dni|hod)\b")

STREET_WORD = (r"(?i:ulica|ul\.|ulice|nám\.|námestie|náměstí|nábrežie|nábřeží|trieda|tr\.|cesta|sídlisko|"
               r"street|st\.|road|rd\.|avenue|ave\.|lane|ln\.|drive|close|way|place|square|court)")
DE_SUFFIX = r"(?:straße|strasse|str\.|gasse|weg|platz|allee|ring|damm|ufer|steig)"
NUM = r"\d{1,5}(?:\s?/\s?\d{1,5})?[a-zA-Z]?(?![\d])"
STREET_NAME = rf"(?:{CW}|\d{{1,2}}\.)(?:[ -](?:{CW}|[a-z]{{1,3}}\.?|\d{{1,2}}\.)){{0,3}}"
STREET = rf"{STREET_NAME} {NUM}"

# 1) [Street Num,] PSČ Town   (SK/CZ)
ADDR_PSC = re.compile(rf"(?:(?:{STREET_WORD} )?{STREET} ?,? ?)?{PSC_SKCZ} +(?P<town>{TOWN})")
# 2) [Street Num,] PLZ Town  (DE/AT/CH)
DE_STREET = rf"[{UP}][{LO}]*{DE_SUFFIX}|(?:{CW} )?{CW} {DE_SUFFIX}|{CW}"
ADDR_PLZ = re.compile(rf"(?:{DE_STREET}) {NUM}(?: ?,? ?|\n){PLZ_DE} +(?P<town>{TOWN})")
# 3) Town, Street Num  /  Street Num, Town (no postal code) after an address keyword
ADDR_CTX = re.compile(
    r"(?:trvale\s+bytom|trvalým?\s+pobyt\w*|trvalé\s+bydliště|bytom|bytem|bydlisk\w*|bydliště|bydlící|"
    r"s\s+pobytom|miesto\s+pobytu|adres[aeouy]\w*|na\s+adrese|doručovac\w+\s+adres\w*|korešpondenčn\w+\s+adres\w*|"
    r"so\s+sídlom|se\s+sídlem|sídl[oa]\w*|miesto\s+podnikania|místo\s+podnikání|"
    r"wohnhaft(?:\s+in)?|anschrift|adresse|wohnort|residing\s+at|resident\s+at|address|domiciled\s+at)"
    r"\s*(?:v|vo|in|at)?\s*:?\s*",
    I,
)
CTX_TAIL = re.compile(r"[^;\n()]{3,90}")
STOP_TAIL = re.compile(
    r",\s*(?:nar\.|narod|r\.\s?č\.|rodn|tel|e-?mail|IČO|DIČ|IČ|OP|č\.\s?OP|PSČ\s*$|ako\s|ďalej|dále|"
    r"geb\.|geboren|Tel|E-Mail|born|phone|email)|\s+(?:ako|ďalej|dále|als|hereinafter|vo\s+veci)\b",
    I,
)
STREET_NUM_ANY = re.compile(rf"(?:{STREET_WORD} )?{STREET}")
STREET_WITH_WORD = re.compile(rf"(?<![\w]){NUM} {STREET_NAME} {STREET_WORD}(?![\w])|{STREET_NAME} {STREET_WORD} {NUM}|"
                              rf"(?<![\w]){STREET_WORD} {STREET}|[{UP}][{LO}]*{DE_SUFFIX} {NUM}|{CW} {DE_SUFFIX} {NUM}")
POBOX = re.compile(r"(?:P\.\s?O\.\s?Box|poštov\w+\s+priečinok|poštovní\s+přihrádka|Postfach)\s*\d{1,6}", I)


def _ok_town(m: re.Match) -> bool:
    return not NOT_TOWN.match(m.group("town"))


def detect_addresses(text: str) -> list[Mention]:
    out: list[Mention] = []
    for rx in (ADDR_PSC, ADDR_PLZ):
        for m in rx.finditer(text):
            if _ok_town(m):
                out.append(Mention(m.start(), m.end(), Cat.ADDRESS, "pattern"))
    for m in UK_POST_RE.finditer(text):
        # a UK postcode narrows down to a few houses: always removed, with the street before it when there is one
        line_start = max(text.rfind("\n", 0, m.start()) + 1, m.start() - 70)
        seg = text[line_start:m.start()]
        start = m.start()
        for rx in (STREET_WITH_WORD, STREET_NUM_ANY):
            sm = list(rx.finditer(seg))
            if sm and re.fullmatch(rf"[ ,]*(?:{TOWN})?[ ,]*", seg[sm[-1].end():]):
                start = line_start + sm[-1].start()
                break
        out.append(Mention(start, m.end(), Cat.ADDRESS, "pattern"))
    for c in ADDR_CTX.finditer(text):
        tm = CTX_TAIL.match(text, c.end())
        if not tm:
            continue
        tail = tm.group(0)
        st = STOP_TAIL.search(tail)
        if st:
            tail = tail[: st.start()]
        tail = tail.rstrip(" ,.")
        # stop right after "PSČ Town" / "PLZ Town": what follows is the sentence, not the address
        pm = re.search(rf"{PSC_SKCZ} +{TOWN}|{PLZ_DE} +{TOWN}", tail)
        if pm:
            tail = tail[: pm.end()]
        # an address needs a house number or a postal code
        if re.search(r"\d", tail) and re.match(rf"[{UP}0-9]", tail):
            out.append(Mention(c.end(), c.end() + len(tail), Cat.ADDRESS, "context"))
    for m in STREET_WITH_WORD.finditer(text):
        out.append(Mention(m.start(), m.end(), Cat.ADDRESS, "pattern"))
    for m in POBOX.finditer(text):
        out.append(Mention(m.start(), m.end(), Cat.ADDRESS, "pattern"))
    return out
