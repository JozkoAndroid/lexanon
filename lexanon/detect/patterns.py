"""Deterministic detectors: numbers with checksums, contacts, dates of birth, IDs.

Every detector returns Mentions with offsets into the given text.
"""
from __future__ import annotations

import re
from datetime import date

from ..model import Cat, Mention
from ..text import LO, UP

I = re.IGNORECASE

# ---------------------------------------------------------------- validators

def rc_shape(s: str) -> bool:
    """Has the shape of a birth number: 9 or 10 digits starting with a plausible YYMMDD (checksum not tested)."""
    d = re.sub(r"\D", "", s)
    if len(d) not in (9, 10):
        return False
    mm, dd = int(d[2:4]), int(d[4:6])
    if mm > 70:
        mm -= 70
    elif mm > 50:
        mm -= 50
    elif mm > 20:
        mm -= 20
    return 1 <= mm <= 12 and 1 <= dd <= 31


def rc_valid(s: str) -> bool:
    """Slovak/Czech birth number (rodné číslo): YYMMDD/XXX(X)."""
    d = re.sub(r"\D", "", s)
    if not rc_shape(d):
        return False
    yy = int(d[0:2])
    if len(d) == 9:
        return yy < 54  # issued before 1954, no checksum
    n = int(d)
    if n % 11 == 0:
        return True
    return int(d[:9]) % 11 == 10 and d[9] == "0"


IBAN_LEN = {"SK": 24, "CZ": 24, "DE": 22, "AT": 20, "HU": 28, "PL": 28, "GB": 22, "CH": 21, "FR": 27, "IT": 27,
            "ES": 24, "NL": 18, "BE": 16, "LU": 20, "IE": 22, "SI": 19, "HR": 21, "LI": 21, "DK": 18, "SE": 24,
            "NO": 15, "FI": 18, "PT": 25, "RO": 24, "BG": 22, "GR": 27, "LT": 20, "LV": 21, "EE": 20, "MT": 31,
            "CY": 28, "UA": 29}


def iban_valid(s: str) -> bool:
    s = re.sub(r"\s", "", s).upper()
    if len(s) < 15 or s[:2] not in IBAN_LEN or len(s) != IBAN_LEN[s[:2]]:
        return False
    r = s[4:] + s[:4]
    num = "".join(str(int(c, 36)) for c in r)
    return int(num) % 97 == 1


def _valid_date(d: int, m: int, y: int) -> bool:
    try:
        date(y, m, d)
        return 1900 <= y <= 2100
    except ValueError:
        return False


# ---------------------------------------------------------------- dates

MONTHS = {
    # sk genitive / nominative, cz genitive, de, en
    "januára": 1, "január": 1, "ledna": 1, "januar": 1, "jänner": 1, "january": 1, "jan": 1,
    "februára": 2, "február": 2, "února": 2, "februar": 2, "february": 2, "feb": 2,
    "marca": 3, "marec": 3, "března": 3, "märz": 3, "march": 3, "mar": 3,
    "apríla": 4, "apríl": 4, "dubna": 4, "april": 4, "apr": 4,
    "mája": 5, "máj": 5, "května": 5, "mai": 5, "may": 5,
    "júna": 6, "jún": 6, "června": 6, "juni": 6, "june": 6, "jun": 6,
    "júla": 7, "júl": 7, "července": 7, "juli": 7, "july": 7, "jul": 7,
    "augusta": 8, "august": 8, "srpna": 8, "aug": 8,
    "septembra": 9, "september": 9, "září": 9, "sept": 9, "sep": 9,
    "októbra": 10, "október": 10, "října": 10, "oktober": 10, "october": 10, "oct": 10, "okt": 10,
    "novembra": 11, "november": 11, "listopadu": 11, "nov": 11,
    "decembra": 12, "december": 12, "prosince": 12, "dezember": 12, "dec": 12, "dez": 12,
}
_MONTH_ALT = "|".join(sorted((re.escape(k) for k in MONTHS), key=len, reverse=True))

DATE_RE = re.compile(
    rf"(?<![\d.])(?:"
    rf"(?P<d1>\d{{1,2}})\s?[./]\s?(?P<m1>\d{{1,2}})\s?[./]\s?(?P<y1>\d{{4}}|\d{{2}})"
    rf"|(?P<d2>\d{{1,2}})\.?\s+(?P<mn2>{_MONTH_ALT})\.?\s+(?P<y2>\d{{4}})"
    rf"|(?P<mn3>{_MONTH_ALT})\.?\s+(?P<d3>\d{{1,2}}),?\s+(?P<y3>\d{{4}})"
    rf"|(?P<y4>\d{{4}})-(?P<m4>\d{{2}})-(?P<d4>\d{{2}})"
    rf")(?![\d])",
    I,
)


def parse_date(m: re.Match) -> tuple[int, int, int] | None:
    g = m.groupdict()
    try:
        if g["d1"]:
            d, mo, y = int(g["d1"]), int(g["m1"]), int(g["y1"])
            if y < 100:
                y += 1900 if y > 30 else 2000
        elif g["d2"]:
            d, mo, y = int(g["d2"]), MONTHS[g["mn2"].lower()], int(g["y2"])
        elif g["d3"]:
            d, mo, y = int(g["d3"]), MONTHS[g["mn3"].lower()], int(g["y3"])
        else:
            d, mo, y = int(g["d4"]), int(g["m4"]), int(g["y4"])
    except (KeyError, ValueError, TypeError):
        return None
    return (d, mo, y) if _valid_date(d, mo, y) else None


BIRTH_CTX = re.compile(
    r"(?:\bnar\.|\bnarod\w*|\bdát(?:um|\.)\s*nar\w*\.?|\bdat(?:um|\.)\s*nar\w*\.?|\bnaroz\w*|\bborn\b(?:\s+on)?|"
    r"\bdate\s+of\s+birth|\bd\.?\s?o\.?\s?b\.?|\bgeb\.|\bgeboren\b(?:\s+am)?|\bgeburtsdatum|\bgeb\.-?datum|"
    r"\bdátum\s+a\s+miesto\s+narodenia|\bdatum\s+a\s+místo\s+narození|(?<!\w)\*)",
    I,
)


def detect_birthdates(text: str) -> list[Mention]:
    out = []
    for m in DATE_RE.finditer(text):
        if not parse_date(m):
            continue
        before = text[max(0, m.start() - 40): m.start()]
        # context keyword must be close (allow "dňa", ":" and a few words)
        ctx = list(BIRTH_CTX.finditer(before))
        if ctx and len(before) - ctx[-1].end() <= 22:
            out.append(Mention(m.start(), m.end(), Cat.BIRTHDATE, "context", extra={"date": parse_date(m)}))
    return out


def date_variant_regex(d: int, mo: int, y: int) -> str:
    """Regex matching the same calendar date in any common format."""
    yy = f"{y % 100:02d}"
    dd = rf"0?{d}"
    mm = rf"0?{mo}"
    names = [k for k, v in MONTHS.items() if v == mo and len(k) > 3]
    sep = r"\s?[./]\s?"
    alts = [
        rf"{dd}{sep}{mm}{sep}(?:{y}|{yy})",
        rf"{dd}\.?\s+(?:{'|'.join(map(re.escape, names))})\.?\s+{y}",
        rf"(?:{'|'.join(map(re.escape, names))})\.?\s+{dd},?\s+{y}",
        rf"{y}-{mo:02d}-{d:02d}",
    ]
    return r"(?<![\d.])(?:" + "|".join(alts) + r")(?!\d)"


# ---------------------------------------------------------------- birth numbers

RC_RE = re.compile(r"(?<![\d/])(\d{2})(\d{2})(\d{2})\s?(/)?\s?(\d{3,4})(?![\d/])")
RC_CTX = re.compile(r"(?:r\.\s?č\.|rodn\w*\s+čísl\w*|rodn\w*\s+č\.|\bRČ\b|\bR\.Č\.|birth\s+number|Geburtsnummer)", I)


def detect_birth_numbers(text: str) -> list[Mention]:
    out = []
    for m in RC_RE.finditer(text):
        s = m.group(0)
        has_slash = m.group(4) is not None
        before = text[max(0, m.start() - 30): m.start()]
        ctx = bool(RC_CTX.search(before))
        if rc_valid(s) and (has_slash or ctx or len(re.sub(r"\D", "", s)) == 10):
            out.append(Mention(m.start(), m.end(), Cat.BIRTH_NUMBER, "pattern"))
        elif ctx and rc_shape(s):
            # labelled as a birth number but the checksum fails: a typo in the source still identifies the person
            out.append(Mention(m.start(), m.end(), Cat.BIRTH_NUMBER, "context"))
        elif has_slash and rc_shape(s) and len(re.sub(r"\D", "", s)) == 10 and not ACC_CTX.search(before):
            out.append(Mention(m.start(), m.end(), Cat.BIRTH_NUMBER, "pattern", "check",
                               reason="Vyzerá ako rodné číslo, ale nesedí kontrolná číslica"))
    return out


# ---------------------------------------------------------------- bank accounts

IBAN_START = re.compile(r"(?<![A-Z0-9])([A-Z]{2})(\d{2})\s?(?=[A-Z0-9])")
ACC_CTX = re.compile(r"(?:účt\w*|účet|č\.\s?ú\.|čísl\w+\s+účtu|bankov\w+\s+spojen\w*|bankovní\s+spojení|konto\w*|"
                     r"kontonummer|account(?:\s+no\.?|\s+number)?|IBAN)", I)
DOMESTIC_ACC = re.compile(r"(?<![\d/-])(?:(\d{1,6})\s?-\s?)?(\d{2,10})\s?/\s?(\d{4})(?![\d/])")
SWIFT_CTX = re.compile(r"(?:SWIFT|BIC)\s*(?:kód|code)?\s*:?\s*$", I)


def detect_accounts(text: str) -> list[Mention]:
    out = []
    for m in IBAN_START.finditer(text):
        cc = m.group(1)
        need = IBAN_LEN.get(cc)
        if not need:
            continue
        # consume alnum chars allowing single spaces until we have `need` characters
        i, got, last = m.start(), 0, m.start()
        while i < len(text) and got < need:
            c = text[i]
            if c.isalnum() and c.isascii():
                got += 1
                last = i + 1
            elif c == " " and i + 1 < len(text) and text[i + 1].isalnum():
                pass
            else:
                break
            i += 1
        cand = text[m.start():last]
        if got == need and iban_valid(cand):
            out.append(Mention(m.start(), last, Cat.ACCOUNT, "pattern", label_base="ÚČET"))
    for m in DOMESTIC_ACC.finditer(text):
        before = text[max(0, m.start() - 45): m.start()]
        if ACC_CTX.search(before) and not RC_CTX.search(before[-30:]):
            out.append(Mention(m.start(), m.end(), Cat.ACCOUNT, "context", label_base="ÚČET"))
    return out


# ---------------------------------------------------------------- phones and e-mails

EMAIL_RE = re.compile(r"(?<![\w.+-])[\w.+-]+@[\w-]+(?:\.[\w-]+)*\.[A-Za-z]{2,}(?![\w-])")
PHONE_INTL = re.compile(r"(?<![\w+])(?:\+|00)\s?(?:421|420|49|43|41|44|36|48|380|1|33|39|34|31|32|40|386|385)"
                        r"[\s/.-]?\(?\d{1,4}\)?(?:[\s/.-]?\d{2,4}){2,4}(?![\d])")
PHONE_SKCZ_MOBILE = re.compile(r"(?<![\d+])0\d{3}[\s/.-]?\d{3}[\s/.-]?\d{3}(?!\d)")
PHONE_CTX = re.compile(r"(?:\btel\b\.?|\btelef[oó]n\w*|\btel\.\s?č\.|\bmobil\w*|\bmob\.|\bphone\b|\bhandy\b|\bfax\b|"
                       r"\btelefonnummer\b|\bkontakt\b)\s*(?:č\.|číslo|no\.|nr\.)?\s*:?\s*", I)
PHONE_AFTER_CTX = re.compile(r"[+\d(][\d\s/().-]{6,22}\d")


def detect_contacts(text: str) -> list[Mention]:
    out = [Mention(m.start(), m.end(), Cat.EMAIL, "pattern") for m in EMAIL_RE.finditer(text)]
    for rx in (PHONE_INTL, PHONE_SKCZ_MOBILE):
        for m in rx.finditer(text):
            out.append(Mention(m.start(), m.end(), Cat.PHONE, "pattern"))
    for c in PHONE_CTX.finditer(text):
        m = PHONE_AFTER_CTX.match(text, c.end())
        if m and len(re.sub(r"\D", "", m.group(0))) >= 7:
            end = m.end()
            out.append(Mention(m.start(), end, Cat.PHONE, "context"))
    return out


# ---------------------------------------------------------------- vehicles

PLATE_SK = re.compile(r"(?<![\w-])[A-Z]{2}[\s-]?\d{3}[\s-]?[A-Z]{2}(?![\w-])")
PLATE_CTX = re.compile(r"(?:EČV|E\.Č\.V\.|ŠPZ|\bRZ\b|evidenčn\w+\s+čísl\w*|registrační\w*\s+značk\w*|kennzeichen|"
                       r"license\s+plate|registration\s+(?:no|number))\s*:?\s*", I)
PLATE_GENERIC = re.compile(r"[A-Z0-9ÄÖÜ]{1,4}[\s-]?[A-Z0-9]{1,4}[\s-]?[A-Z0-9]{1,5}")
VIN_RE = re.compile(r"(?<![A-Z0-9])[A-HJ-NPR-Z0-9]{17}(?![A-Z0-9])")


def detect_vehicles(text: str) -> list[Mention]:
    out = []
    for m in PLATE_SK.finditer(text):
        out.append(Mention(m.start(), m.end(), Cat.VEHICLE, "pattern", label_base="EČV"))
    for c in PLATE_CTX.finditer(text):
        m = PLATE_GENERIC.match(text, c.end())
        if m and re.search(r"\d", m.group(0)) and re.search(r"[A-Z]", m.group(0)):
            out.append(Mention(m.start(), m.end(), Cat.VEHICLE, "context", label_base="EČV"))
    for m in VIN_RE.finditer(text):
        s = m.group(0)
        if sum(c.isdigit() for c in s) >= 3 and sum(c.isalpha() for c in s) >= 2:
            out.append(Mention(m.start(), m.end(), Cat.VEHICLE, "pattern", label_base="VIN"))
    return out


# ---------------------------------------------------------------- ID documents, tax and company IDs

ID_CTX = re.compile(
    r"(?:\bOP\b|občiansk\w+\s+preukaz\w*|občansk\w+\s+průkaz\w*|č\.\s?OP|číslo\s+OP|cestovn\w+\s+pas\w*|"
    r"\bpas\w*\s+č\.|\bpasu\b|\bpas\b|vodičsk\w+\s+preukaz\w*|řidičsk\w+\s+průkaz\w*|personalausweis\w*|"
    r"reisepass\w*|ausweis(?:nummer)?|führerschein\w*|passport(?:\s+no\.?|\s+number)?|id\s+card|"
    r"identity\s+card|driving\s+licen[cs]e|preukaz\w*\s+(?:totožnosti|poistenca)|číslo\s+(?:dokladu|preukazu)|"
    r"doklad\w*\s+totožnosti)\s*(?:č\.|číslo|no\.|nr\.|number)?\s*:?\s*",
    I,
)
ID_TOKEN = re.compile(r"[A-Z]{0,3}\s?\d{5,10}[A-Z]?|[A-Z0-9]{6,12}")

TAX_CTX = [
    (re.compile(r"(?:\bIČO\b|\bIČ\b(?!\s*DPH))\s*:?\s*", I), re.compile(r"\d{2}\s?\d{3}\s?\d{3}|\d{6}"), "IČO"),
    (re.compile(r"\bDIČ\b\s*:?\s*", I), re.compile(r"(?:CZ|SK)?\s?\d{8,10}"), "DIČ"),
    (re.compile(r"\bIČ\s*DPH\b\s*:?\s*", I), re.compile(r"[A-Z]{2}\s?\d{8,12}"), "IČ DPH"),
    (re.compile(r"(?:USt-?Id(?:Nr)?\.?|Umsatzsteuer-?ID|VAT\s+(?:no|number|ID))\s*:?\s*", I),
     re.compile(r"[A-Z]{2}\s?[A-Z0-9]{8,12}"), "DIČ"),
    (re.compile(r"(?:Steuer-?ID|Steueridentifikationsnummer|IdNr\.?)\s*:?\s*", I),
     re.compile(r"\d{2}\s?\d{3}\s?\d{3}\s?\d{3}"), "DAŇ. ID"),
    (re.compile(r"Steuernummer\s*:?\s*", I), re.compile(r"\d{2,3}/\d{3,4}/\d{4,5}"), "DAŇ. ID"),
    (re.compile(r"(?:Sozialversicherungsnummer|SV-Nummer|Versicherungsnummer)\s*:?\s*", I),
     re.compile(r"\d{2}\s?\d{6}\s?[A-Z]\s?\d{3}"), "POISTENIE"),
    (re.compile(r"(?:National\s+Insurance\s+(?:no|number)|\bNINO\b)\s*:?\s*", I),
     re.compile(r"[A-Z]{2}\s?\d{2}\s?\d{2}\s?\d{2}\s?[A-D]"), "POISTENIE"),
    (re.compile(r"(?:\bSSN\b|social\s+security\s+(?:no|number))\s*:?\s*", I), re.compile(r"\d{3}-\d{2}-\d{4}"), "POISTENIE"),
    (re.compile(r"(?:číslo\s+poistenca|č\.\s?poistenca|číslo\s+pojištěnce)\s*:?\s*", I), re.compile(r"\d{9,10}|\d{6}/\d{3,4}"), "POISTENIE"),
]


def detect_ids(text: str) -> list[Mention]:
    out = []
    for c in ID_CTX.finditer(text):
        m = ID_TOKEN.match(text, c.end())
        if m and sum(ch.isdigit() for ch in m.group(0)) >= 4:
            out.append(Mention(m.start(), m.end(), Cat.ID_DOC, "context", label_base="DOKLAD"))
    for ctx, tok, label in TAX_CTX:
        for c in ctx.finditer(text):
            m = tok.match(text, c.end())
            if m:
                cat = Cat.COMPANY_ID if label in ("IČO", "DIČ", "IČ DPH") else Cat.ID_DOC
                out.append(Mention(m.start(), m.end(), cat, "context", label_base=label))
    return out


# ---------------------------------------------------------------- case numbers

CASE_CTX = re.compile(r"(?:sp\.\s?zn\.|spisov\w+\s+značk\w*|č\.\s?k\.|číslo\s+konania|č\.\s?j\.|čj\.|"
                      r"\bAz\.|Aktenzeichen|Geschäftszeichen|case\s+no\.?|case\s+number|file\s+no\.?)\s*:?\s*", I)
CASE_TOKEN = re.compile(rf"\d{{1,3}} ?[{UP}{LO}]{{1,5}} ?/ ?\d{{1,6}} ?/ ?\d{{2,4}}(?: ?[-/] ?\d{{1,6}})*"
                        rf"|\d{{0,3}}\s?[{UP}{LO}]{{1,5}}\s?\d{{1,6}}\s?/\s?\d{{2,4}}(?:\s?[-/]\s?\d{{1,6}})*"
                        rf"|\d{{1,6}}\s?/\s?\d{{2,4}}(?:\s?[-/]\s?\d{{1,6}})*")


def detect_case_numbers(text: str) -> list[Mention]:
    out = []
    for c in CASE_CTX.finditer(text):
        m = CASE_TOKEN.match(text, c.end())
        if m:
            out.append(Mention(m.start(), m.end(), Cat.CASE_NO, "context"))
    return out


def detect_all(text: str) -> list[Mention]:
    out: list[Mention] = []
    for f in (detect_birthdates, detect_birth_numbers, detect_accounts, detect_contacts, detect_vehicles,
              detect_ids, detect_case_numbers):
        out.extend(f(text))
    return out
