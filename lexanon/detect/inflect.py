"""Slovak / Czech name forms.

Given a name in any form we generate the forms it can take in the other
grammatical cases, so "Novák" also finds "Nováka", "Novákovi", "Novákom",
"Novákem"... Over-generation is fine: forms are only ever matched as whole,
capitalized words.
"""
from __future__ import annotations

from functools import lru_cache

SOFT = set("cčšžťďňjľřź")
VOWELS = set("aáeéěiíoóôuúůyý")

# masculine noun-type surname endings (Novák -> Nováka, Novákovi ...)
_MASC = ["", "a", "ovi", "om", "e", "u", "em", "ove", "ovia", "ov", "ovci", "ovcov", "ovcom", "ovcami", "ovcoch",
         "ových", "ovým", "ovými", "y", "ům", "ech", "s", "'s", "ens"]
_MASC_SOFT = ["", "a", "ovi", "om", "e", "i", "em", "ovia", "ov", "ovci", "ovcov", "ovcom", "ovcami", "s", "'s"]
# adjective-type masculine (Novotný -> Novotného)
_ADJ_M = ["ý", "ého", "ému", "om", "ým", "í", "ých", "ými", "ém"]
_ADJ_M_I = ["í", "ího", "ímu", "om", "ím", "ích", "ími"]  # Krejčí, Jiří-like
# adjective-type feminine (Novotná, Nováková)
_ADJ_F = ["á", "ej", "ú", "ou", "é"]
# feminine noun-type (Jana, Mária)
_FEM_A = ["a", "y", "e", "u", "ou", "o", "i", "ách", "ám"]
_FEM_IA = ["a", "e", "i", "u", "ou", "í", "o"]
# masculine ending -a (Kuba, Sloboda, Hora)
_MASC_A = ["a", "u", "ovi", "om", "y", "ou", "o", "e", "ovia", "ov"]
_MASC_O = ["o", "a", "ovi", "om", "u", "em"]
_MASC_E = ["e", "eho", "emu", "em", "ovi", "a", "u", "om"]


def _fleeting(stem: str) -> list[str]:
    """Peter -> Petr, Marek -> Mark, Pavlíček -> Pavlíčk, Hrubec -> Hrubc, Šimek -> Šimk."""
    out = []
    if len(stem) >= 4 and stem[-2] in "eo" and stem[-1] not in VOWELS:
        out.append(stem[:-2] + stem[-1])
    return out


@lru_cache(maxsize=50000)
def forms(name: str) -> frozenset[str]:
    """All forms of a single-token name (first name or surname)."""
    n = name.strip()
    if not n or not n[0].isalpha():
        return frozenset({n})
    if "-" in n:  # double-barrelled: Nováková-Horváthová -> combine forms of parts pairwise (same case)
        parts = n.split("-")
        if len(parts) == 2:
            a, b = sorted(forms(parts[0])), sorted(forms(parts[1]))
            out = {n}
            # pair forms by position in sorted list is meaningless; take cross product but cap size
            for x in a[:12]:
                for y in b[:12]:
                    out.add(f"{x}-{y}")
            return frozenset(out)
    low = n.lower()
    out: set[str] = {n}

    def add(stem: str, ends: list[str]) -> None:
        for e in ends:
            out.add(stem + e)

    if low.endswith(("ová", "ská", "cká", "ná", "lá", "tá", "dá", "rá", "vá", "há", "ká", "má", "bá", "pá", "zá", "šá", "čá", "žá")) and len(n) > 3:
        add(n[:-1], _ADJ_F)
    elif low.endswith("á") and len(n) > 3:
        add(n[:-1], _ADJ_F)
    elif low.endswith("ý") and len(n) > 3:
        add(n[:-1], _ADJ_M)
    elif low.endswith("í") and len(n) > 3:
        add(n[:-1], _ADJ_M_I)
        out.add(n)
    elif low.endswith("ia") and len(n) > 3:
        add(n[:-1], _FEM_IA)
    elif low.endswith("a"):
        add(n[:-1], _FEM_A)
        add(n[:-1], _MASC_A)
    elif low.endswith("o"):
        add(n[:-1], _MASC_O)
    elif low.endswith(("e", "ě")):
        add(n[:-1], _MASC_E)
        out.add(n)
    elif low.endswith(("u", "ů", "i", "y")):
        out.add(n + "s")
    else:  # consonant
        ends = _MASC_SOFT if low[-1] in SOFT else _MASC
        add(n, ends)
        for st in _fleeting(n):
            add(st, ends)
    return frozenset(x for x in out if len(x) >= 2)


# Endings to strip when guessing the base form of an inflected token.
_STRIP = [
    ("ovcami", ""), ("ovcoch", ""), ("ovcov", ""), ("ovcom", ""), ("ovci", ""), ("ovia", ""), ("ových", ""),
    ("ovým", ""), ("ého", "ý"), ("ému", "ý"), ("ými", "ý"), ("ých", "ý"), ("ým", "ý"), ("ího", "í"), ("ímu", "í"),
    ("ovi", ""), ("ou", "a"), ("ou", "á"), ("ej", "á"), ("om", ""), ("em", ""), ("ú", "á"), ("é", "á"),
    ("u", "a"), ("y", "a"), ("e", "a"), ("i", "a"), ("a", ""), ("u", ""), ("e", ""), ("ov", ""), ("s", ""),
]


def base_candidates(token: str) -> set[str]:
    """Possible nominative forms of an inflected token (including the token itself)."""
    t = token
    cands = {t}
    low = t.lower()
    for suf, rep in _STRIP:
        if low.endswith(suf) and len(t) - len(suf) >= 2:
            stem = t[: len(t) - len(suf)] + rep
            cands.add(stem)
            # re-insert fleeting e: Petra -> Peter, Marka -> Marek, Pavlíčka -> Pavlíček
            if rep == "" and len(stem) >= 3 and stem[-1] not in VOWELS and stem[-2] not in VOWELS:
                cands.add(stem[:-1] + "e" + stem[-1])
                cands.add(stem[:-1] + "o" + stem[-1])
    return cands


def same_name(a: str, b: str) -> bool:
    """True if two single tokens are forms of the same name."""
    if a == b:
        return True
    return b in forms(a) or a in forms(b) or bool(base_candidates(a) & base_candidates(b) - {""})
