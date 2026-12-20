"""The anonymization pipeline for one case (a batch of files about the same matter).

detect mentions -> build values (one per real person / number / address)
-> search every form of every value everywhere -> occurrences -> labels.
"""
from __future__ import annotations

import heapq
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from .detect import addresses, names, ner, patterns
from .detect.inflect import forms, same_name
from .detect import namedata as nd
from .model import CATEGORY_INFO, PRIORITY, Cat, Mention, Occurrence, Value
from .text import digits, flex_literal, flex_number, fold, norm_ws, strip_diacritics

Progress = Callable[[str, float], None]
SOURCE_RANK = {"user": 9, "manual": 9, "role": 7, "title": 7, "honorific": 6, "gazetteer": 5, "maiden": 5, "ner": 3,
               "surname": 1}


@dataclass
class Settings:
    categories: dict[str, bool] = field(default_factory=lambda: {c.value: True for c in Cat})
    keep: list[str] = field(default_factory=list)       # always keep (e.g. her own name and office)
    remove_images: bool = False
    use_model: bool = True

    @classmethod
    def from_dict(cls, d: dict) -> "Settings":
        s = cls()
        s.categories.update({k: bool(v) for k, v in (d.get("categories") or {}).items()})
        s.keep = [k for k in (d.get("keep") or []) if isinstance(k, str) and k.strip()]
        s.remove_images = bool(d.get("remove_images", False))
        s.use_model = bool(d.get("use_model", True))
        return s

    def to_dict(self) -> dict:
        return {"categories": self.categories, "keep": self.keep, "remove_images": self.remove_images,
                "use_model": self.use_model}


TITLE_STRIP = re.compile(
    r"^(?:(?:" + "|".join(re.escape(t) for t in sorted(nd.TITLES, key=len, reverse=True)) + r")\.?\s*,?\s*)+"
)
POST_TITLE_STRIP = re.compile(r"(?:,?\s*(?:" + "|".join(re.escape(t) for t in nd.POST_TITLES) + r")\.?)+$")
HON_STRIP = re.compile(r"^(?:" + "|".join(re.escape(h) for h in sorted(nd.HONORIFICS, key=len, reverse=True)) + r")\.?\s+")


def clean_person(s: str) -> str:
    s = norm_ws(s)
    s = HON_STRIP.sub("", s)
    s = TITLE_STRIP.sub("", s)
    s = POST_TITLE_STRIP.sub("", s)
    return s.strip(" ,.;:")


class Case:
    def __init__(self, settings: Settings | None = None):
        self.settings = settings or Settings()
        self.docs: list = []              # format handlers (see formats/)
        self.user_names: list[str] = []
        self.values: dict[int, Value] = {}
        self.occ: dict[int, list[Occurrence]] = {}   # doc index -> occurrences
        self._next = 1
        self._manual: list[tuple[str, Cat]] = []
        self._decisions: dict[str, bool] = {}        # value key -> enabled, survives re-analysis

    # ------------------------------------------------------------------ values

    def _new_value(self, cat: Cat, display: str, label_base: str | None, conf: str, src: str, reason: str = "") -> Value:
        v = Value(id=self._next, cat=cat, display=display, label_base=label_base or CATEGORY_INFO[cat][1],
                  confidence=conf, reason=reason, sources={src})
        self._next += 1
        self.values[v.id] = v
        return v

    def _key(self, v: Value) -> str:
        if v.cat == Cat.PERSON:
            return "p:" + "|".join(sorted(fold(s) for s in v.surnames)) + "/" + "|".join(sorted(fold(f) for f in v.first_names))
        return f"{v.cat.value}:{fold(v.display)}"

    def _add_person(self, text: str, conf: str, src: str, reason: str = "", label_base: str | None = None) -> Value | None:
        name = clean_person(text)
        if not name or len(name) < 2:
            return None
        toks = name.split()
        if all(t in nd.STOP_CAP for t in toks):
            return None
        if label_base is None and len(toks) == 1 and names.first_base(toks[0]):
            # a lone first name belongs to the one known person who has it, if there is exactly one
            fb = names.first_base(toks[0])
            owners = [v for v in self.values.values() if v.cat == Cat.PERSON and v.label_base == "OSOBA"
                      and any(same_name(fb, f) for f in v.first_names)]
            if len(owners) == 1:
                owners[0].sources.add(src)
                return owners[0]
        if label_base == "RODNÉ PRIEZVISKO":
            first, sur = set(), {toks[-1]}
        else:
            first, sur = names.person_parts(name)
        if not sur:
            return None
        first = {f for f in first if all(names.gender_ok(f, s) for s in sur)}
        rank = SOURCE_RANK.get(src, 1)
        # merge into an existing person with the same surname and compatible first names
        for v in self.values.values():
            if v.cat != Cat.PERSON or v.label_base != (label_base or "OSOBA"):
                continue
            if any(same_name(a, b) for a in sur for b in v.surnames):
                if not first or not v.first_names or any(same_name(a, b) for a in first for b in v.first_names):
                    v.first_names |= first
                    v.surnames |= sur   # "Novákovi" first, "Novák" later: both bases are needed for the search
                    if conf == "high":
                        v.confidence = "high"
                        v.reason = ""
                    v.sources.add(src)
                    cur = getattr(v, "_rank", 0)
                    if rank > cur or (rank == cur and len(name.split()) > len(v.display.split())):
                        if first or not v.first_names:
                            v.display = name
                            v._rank = rank  # type: ignore[attr-defined]
                    return v
        v = self._new_value(Cat.PERSON, name, label_base or "OSOBA", conf, src, reason)
        v.first_names, v.surnames = first, sur
        v._rank = rank  # type: ignore[attr-defined]
        return v

    def _add_other(self, m: Mention, text: str) -> Value | None:
        raw = norm_ws(text)
        if not raw:
            return None
        if m.cat in (Cat.BIRTH_NUMBER, Cat.ACCOUNT, Cat.PHONE, Cat.ID_DOC, Cat.VEHICLE, Cat.COMPANY_ID, Cat.CASE_NO):
            key = re.sub(r"[^0-9A-Za-z]", "", raw).upper()
            if m.cat == Cat.PHONE:
                d = digits(raw)
                for cc in ("00421", "00420", "0049", "0043"):
                    if d.startswith(cc):
                        d = "0" + d[len(cc):]
                for cc in ("421", "420", "49", "43"):
                    if raw.strip().startswith("+") and d.startswith(cc):
                        d = "0" + d[len(cc):]
                key = d
        elif m.cat == Cat.BIRTHDATE:
            dt = m.extra.get("date")
            key = f"{dt[2]:04d}-{dt[1]:02d}-{dt[0]:02d}" if dt else raw
        else:
            key = fold(raw)
        for v in self.values.values():
            if v.cat == m.cat and v.extra_key == key:
                v.surfaces.add(raw)
                v.sources.add(m.source)
                if m.confidence == "high":
                    v.confidence = "high"
                return v
        v = self._new_value(m.cat, raw, m.label_base, m.confidence, m.source, m.reason)
        v.extra_key = key  # type: ignore[attr-defined]
        v.surfaces.add(raw)
        if m.cat == Cat.BIRTHDATE and m.extra.get("date"):
            v.date = m.extra["date"]  # type: ignore[attr-defined]
        return v

    # ------------------------------------------------------------------ detection

    def detect_doc(self, text: str) -> list[Mention]:
        # cached: adding a value by hand re-runs the analysis, but the text (and the slow model) did not change
        key = (hash(text), len(text), self.settings.use_model)
        cache = self.__dict__.setdefault("_mention_cache", {})
        if key not in cache:
            ms = patterns.detect_all(text)
            ms += addresses.detect_addresses(text)
            ms += names.detect_persons(text)
            if self.settings.use_model:
                ms += ner.detect_ner(text)
            cache[key] = ms
        return list(cache[key])

    def analyze(self, progress: Progress | None = None) -> None:
        progress = progress or (lambda *_: None)
        self.values.clear()
        self._next = 1
        for n in self.user_names:
            v = self._add_person(n, "high", "user")
            if v:
                v.surfaces.add(norm_ws(n))
        for i, doc in enumerate(self.docs):
            progress(f"Hľadám osobné údaje: {doc.name}", i / max(1, len(self.docs)))
            text = doc.full_text
            for m in self.detect_doc(text):
                seg = text[m.start:m.end]
                if m.cat == Cat.PERSON:
                    v = self._add_person(seg, m.confidence, m.source, m.reason, m.label_base)
                    if v:
                        v.surfaces.add(norm_ws(seg))
                else:
                    self._add_other(m, seg)
        for t, cat in self._manual:
            if cat == Cat.PERSON:
                v = self._add_person(t, "high", "manual")
                if v:
                    v.surfaces.add(norm_ws(t))
            else:
                self._add_other(Mention(0, len(t), cat, "manual"), t)
        self._drop_contained_persons()
        self._apply_settings()
        progress("Hľadám všetky výskyty", 0.9)
        self.find_occurrences()
        progress("Hotovo", 1.0)

    def _drop_contained_persons(self) -> None:
        """A 'person' found only by weak sources that is really part of an address/company is dropped later
        by overlap resolution; here we only remove persons whose every token is a stop word or a title."""
        for vid in [k for k, v in self.values.items() if v.cat == Cat.PERSON]:
            v = self.values[vid]
            if all(s in nd.STOP_CAP for s in v.surnames):
                del self.values[vid]
                continue
            # a lone first name seen before its full name: fold it into the one person who has that first name
            if not v.first_names and len(v.surnames) == 1 and v.label_base == "OSOBA":
                fb = names.first_base(next(iter(v.surnames)))
                if fb and v.sources <= {"ner", "surname", "gazetteer"}:
                    owners = [o for o in self.values.values() if o is not v and o.cat == Cat.PERSON
                              and o.label_base == "OSOBA" and any(same_name(fb, f) for f in o.first_names)]
                    if len(owners) == 1:
                        owners[0].sources |= v.sources
                        owners[0].surfaces |= v.surfaces
                        del self.values[vid]

    def _apply_settings(self) -> None:
        keep = [fold(norm_ws(k)) for k in self.settings.keep]
        for v in self.values.values():
            v.enabled = self.settings.categories.get(v.cat.value, True)
            if keep:
                fd = fold(v.display)
                for k in keep:
                    if not k:
                        continue
                    if fd == k or (v.cat == Cat.PERSON and (fd in k or all(fold(s) in k for s in v.surnames))):
                        v.enabled = False
                        v.kept_by_setting = True
            key = self._key(v)
            if key in self._decisions:
                v.enabled = self._decisions[key]

    # ------------------------------------------------------------------ search

    def value_regex(self, v: Value) -> re.Pattern | None:
        if v.cat == Cat.PERSON:
            fs: set[str] = set()
            for f in v.first_names:
                fs |= forms(f)
                fs.add(f[0] + ".")
            ss: set[str] = set()
            for s in v.surnames:
                ss |= forms(s)
            ss |= {strip_diacritics(x) for x in ss}
            fs |= {x.upper() for x in fs if not x.endswith(".")}
            ss |= {x.upper() for x in ss}
            # first-name-only mentions are allowed when no other person shares the first name
            alone_first = set()
            for f in v.first_names:
                if len(f) >= 3 and not any(o is not v and o.cat == Cat.PERSON and any(same_name(f, g) for g in o.first_names)
                                           for o in self.values.values()):
                    alone_first |= {x for x in forms(f) if not x.endswith(".")}
            S = "|".join(re.escape(x) for x in sorted(ss, key=len, reverse=True))
            parts = [rf"(?:(?:{'|'.join(re.escape(x) for x in sorted(fs, key=len, reverse=True))})\s+){{0,2}}(?:{S})"
                     rf"(?:\s+(?:{'|'.join(re.escape(x) for x in sorted(fs, key=len, reverse=True) if not x.endswith('.'))}))?"
                     if fs else rf"(?:{S})"]
            if alone_first:
                parts.append("|".join(re.escape(x) for x in sorted(alone_first, key=len, reverse=True)))
            for s in v.surfaces:
                parts.append(flex_literal(s))
            pat = "|".join(f"(?:{p})" for p in parts if p)
            return re.compile(rf"(?<![\w]){pattern_group(pat)}(?![\w])")
        if v.cat == Cat.BIRTHDATE and getattr(v, "date", None):
            d, m, y = v.date  # type: ignore[attr-defined]
            return re.compile(patterns.date_variant_regex(d, m, y), re.IGNORECASE)
        if v.cat == Cat.EMAIL:
            return re.compile(rf"(?<![\w.+-])(?:{'|'.join(re.escape(s) for s in v.surfaces)})(?![\w-])", re.IGNORECASE)
        if v.cat in (Cat.BIRTH_NUMBER, Cat.ACCOUNT, Cat.ID_DOC, Cat.VEHICLE, Cat.COMPANY_ID, Cat.CASE_NO):
            alts = {flex_number(s) for s in v.surfaces if re.sub(r"\W", "", s)}
            return re.compile(rf"(?<![\w])(?:{'|'.join(sorted(alts, key=len, reverse=True))})(?![\w])", re.IGNORECASE) if alts else None
        if v.cat == Cat.PHONE:
            alts = set()
            for s in v.surfaces:
                d = digits(s)
                if s.strip().startswith(("+", "00")):
                    d2 = d[2:] if d.startswith("00") else d
                    alts.add(r"(?:\+|00)\s?" + flex_number(d2))
                alts.add(flex_number(d))
                key = v.extra_key or d
                if key.startswith("0") and not key.startswith("00"):
                    rest = key[1:]
                    for cc in ("421", "420", "49", "43"):
                        alts.add(r"(?:\+|00)\s?" + flex_number(cc + rest))
                    alts.add(flex_number(key))
            return re.compile(rf"(?<![\w+])(?:{'|'.join(sorted(alts, key=len, reverse=True))})(?!\d)")
        if v.cat == Cat.ADDRESS:
            alts = set()
            for s in v.surfaces:
                alts.add(flex_literal(s))
                first = s.split(",")[0].strip()
                if first != s and re.search(r"\d", first) and re.search(r"[^\W\d]{3}", first) and len(first) >= 5:
                    alts.add(flex_literal(first))
            return re.compile(rf"(?<![\w])(?:{'|'.join(sorted(alts, key=len, reverse=True))})(?![\w])")
        alts = {flex_literal(s) for s in v.surfaces}
        return re.compile(rf"(?<![\w])(?:{'|'.join(alts)})(?![\w])") if alts else None

    def find_occurrences(self) -> None:
        regs = [(v, self.value_regex(v)) for v in self.values.values()]
        regs = [(v, r) for v, r in regs if r is not None]
        for v in self.values.values():
            v.count = 0
            v.order_key = (10**9, 0, 0)
        self.occ = {}
        for di, doc in enumerate(self.docs):
            found = []
            for ui, text in enumerate(doc.units):
                cands = []
                for v, rx in regs:
                    for m in rx.finditer(text):
                        if m.end() > m.start():
                            cands.append((m.start(), m.end(), v))
                cands.sort(key=lambda c: (c[0], -(c[1] - c[0]), -PRIORITY[c[2].cat]))
                rx_of = {v.id: rx for v, rx in regs}
                heap = [(s, -(e - s), -PRIORITY[v.cat], k, e, v) for k, (s, e, v) in enumerate(cands)]
                heapq.heapify(heap)
                tie = len(heap)
                last_end = -1
                while heap:
                    s, _, _, _, e, v = heapq.heappop(heap)
                    if s < last_end:
                        # overlaps an earlier match: look for this value again right after it, so a match that
                        # reached too far back ("Ján\nMária Kováčová") is not lost entirely
                        m2 = rx_of[v.id].search(text, last_end)
                        if m2 and m2.end() > m2.start() and m2.start() < e:
                            tie += 1
                            heapq.heappush(heap, (m2.start(), -(m2.end() - m2.start()), -PRIORITY[v.cat], tie,
                                                  m2.end(), v))
                        continue
                    prev = found[-1] if found else None
                    if (prev and prev.unit == ui and prev.value_id == v.id and len(text[prev.end:s]) <= 3
                            and not text[prev.end:s].strip()):
                        # "Ján" + "Novák" found separately: one occurrence, one label
                        found[-1] = Occurrence(ui, prev.start, e, v.id, text[prev.start:e])
                    else:
                        found.append(Occurrence(ui, s, e, v.id, text[s:e]))
                    last_end = e
            self.occ[di] = found
            for o in found:
                v = self.values[o.value_id]
                v.count += 1
                v.order_key = min(v.order_key, (di, o.unit, o.start))
        # values that never occur (e.g. a user name not present) stay listed with count 0
        self.assign_labels()

    def assign_labels(self) -> None:
        counters: dict[str, int] = {}
        for v in sorted(self.values.values(), key=lambda v: v.order_key):
            counters[v.label_base] = counters.get(v.label_base, 0) + 1
            v.label = f"{v.label_base} {counters[v.label_base]}"

    # ------------------------------------------------------------------ edits from the UI

    def set_enabled(self, vid: int, enabled: bool) -> None:
        v = self.values[vid]
        v.enabled = enabled
        v.confidence = "high"
        self._decisions[self._key(v)] = enabled

    def add_manual(self, text: str, cat: Cat) -> None:
        text = norm_ws(text)
        if text:
            self._manual.append((text, cat))

    def active_occurrences(self, di: int) -> list[Occurrence]:
        return [o for o in self.occ.get(di, []) if self.values[o.value_id].enabled]

    def mapping(self) -> dict[str, str]:
        return {v.label: v.display for v in self.values.values() if v.enabled and v.count}

    # ------------------------------------------------------------------ file names

    def anonymize_filename(self, name: str) -> str:
        p = Path(name)
        stem = p.stem
        folded = "".join(fold(c)[:1] if fold(c) else c for c in stem)
        spaced = re.sub(r"[_.\-]", " ", folded)   # one char for one char: positions stay aligned with stem
        out = list(stem)
        hits = []
        for v in self.values.values():
            if not v.enabled:
                continue
            terms = set()
            if v.cat == Cat.PERSON:
                for s in v.surnames:
                    terms |= {fold(x) for x in forms(s)}
                terms |= {fold(f) for f in v.first_names if len(f) >= 3}
            else:
                terms |= {fold(s) for s in v.surfaces}
                if v.cat in (Cat.BIRTH_NUMBER, Cat.PHONE, Cat.ACCOUNT, Cat.ID_DOC):
                    terms |= {digits(s) for s in v.surfaces if len(digits(s)) >= 6}
            for t in terms:
                if len(t) < 3:
                    continue
                for m in re.finditer(rf"(?<![a-z0-9]){re.escape(t)}(?![a-z0-9])", spaced):
                    hits.append((m.start(), m.end(), v.label))
        hits.sort(key=lambda h: (h[0], -(h[1] - h[0])))
        last = -1
        repl = []
        for s, e, lab in hits:
            if s >= last:
                repl.append((s, e, lab))
                last = e
        for s, e, lab in reversed(repl):
            out[s:e] = list(lab)
        new_stem = "".join(out)
        new_stem = re.sub(r"(OSOBA \d+)([ _-]+\1)+", r"\1", new_stem)
        return f"{new_stem} (anonymizované)"


def pattern_group(p: str) -> str:
    return f"(?:{p})"
