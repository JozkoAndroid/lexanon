"""Core data types shared by detection, formats and the UI."""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class Cat(str, Enum):
    PERSON = "osoba"
    ADDRESS = "adresa"
    BIRTHDATE = "datum_nar"
    BIRTH_NUMBER = "rodne_cislo"
    ID_DOC = "doklad"
    ACCOUNT = "ucet"
    PHONE = "telefon"
    EMAIL = "email"
    VEHICLE = "vozidlo"
    COMPANY_ID = "ico"
    CASE_NO = "spis"


# Category -> (UI group name, default label base). Order = display order in the UI.
CATEGORY_INFO: dict[Cat, tuple[str, str]] = {
    Cat.PERSON: ("Osoby", "OSOBA"),
    Cat.ADDRESS: ("Adresy", "ADRESA"),
    Cat.BIRTHDATE: ("Dátumy narodenia", "DÁTUM NARODENIA"),
    Cat.BIRTH_NUMBER: ("Rodné čísla", "RODNÉ ČÍSLO"),
    Cat.ID_DOC: ("Čísla dokladov", "DOKLAD"),
    Cat.ACCOUNT: ("Bankové účty", "ÚČET"),
    Cat.PHONE: ("Telefóny", "TELEFÓN"),
    Cat.EMAIL: ("E-maily", "E-MAIL"),
    Cat.VEHICLE: ("Vozidlá", "EČV"),
    Cat.COMPANY_ID: ("IČO a DIČ", "IČO"),
    Cat.CASE_NO: ("Spisové značky", "SPIS. ZN."),
}

# Higher wins when two detections overlap with equal length.
PRIORITY = {
    Cat.EMAIL: 10, Cat.ACCOUNT: 9, Cat.BIRTH_NUMBER: 9, Cat.ID_DOC: 8, Cat.PHONE: 8,
    Cat.COMPANY_ID: 7, Cat.VEHICLE: 7, Cat.CASE_NO: 6, Cat.BIRTHDATE: 6,
    Cat.ADDRESS: 5, Cat.PERSON: 4,
}


@dataclass
class Mention:
    """One raw detection inside a text, before values are built."""
    start: int
    end: int
    cat: Cat
    source: str                 # "pattern", "context", "gazetteer", "ner", "user", "manual"
    confidence: str = "high"    # "high" or "check"
    label_base: str | None = None
    reason: str = ""            # short Slovak explanation for "check" items
    extra: dict = field(default_factory=dict)


@dataclass
class Value:
    """One distinct personal datum (e.g. the person Ján Novák) across the whole case."""
    id: int
    cat: Cat
    display: str
    label_base: str
    confidence: str = "high"
    reason: str = ""
    sources: set[str] = field(default_factory=set)
    enabled: bool = True
    kept_by_setting: bool = False
    # person specifics
    first_names: set[str] = field(default_factory=set)
    surnames: set[str] = field(default_factory=set)
    # literal surface forms seen in documents (used for search + leak check)
    surfaces: set[str] = field(default_factory=set)
    label: str = ""
    count: int = 0
    order_key: tuple = (0, 0, 0)
    extra_key: str = ""
    date: tuple | None = None


@dataclass
class Occurrence:
    unit: int        # index of the text unit inside a file
    start: int
    end: int
    value_id: int
    text: str
