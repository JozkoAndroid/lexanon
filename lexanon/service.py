"""Opening files, saving anonymized copies, and the leak check that guards every save."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from .engine import Case
from .formats.common import UserError
from .formats.docx import DocxDoc
from .formats.image import ImageDoc
from .formats.pdf import PdfDoc
from .model import Cat
from .text import flex_literal

PDF_EXT = {".pdf"}
DOCX_EXT = {".docx"}
IMG_EXT = {".jpg", ".jpeg", ".png", ".tif", ".tiff", ".bmp", ".webp", ".heic", ".heif", ".gif"}
SUPPORTED = PDF_EXT | DOCX_EXT | IMG_EXT


def open_document(name: str, data: bytes, progress=None):
    ext = Path(name).suffix.lower()
    if ext in PDF_EXT:
        return PdfDoc(name, data, progress)
    if ext in DOCX_EXT:
        return DocxDoc(name, data, progress)
    if ext in IMG_EXT:
        return ImageDoc(name, data, progress)
    if ext == ".doc":
        raise UserError("Starý formát .doc nie je podporovaný. Otvorte súbor vo Worde a uložte ho ako .docx.")
    raise UserError(f"Formát {ext or 'bez prípony'} nie je podporovaný. Lexanon spracuje PDF, Word (.docx) a obrázky.")


@dataclass
class SaveResult:
    name: str
    ok: bool
    out_path: str = ""
    checked_values: int = 0
    leaks: list[dict] = field(default_factory=list)
    message: str = ""


def _doc_values(case: Case, di: int) -> list:
    ids = {o.value_id for o in case.active_occurrences(di)}
    return [case.values[i] for i in ids]


def find_leaks(case: Case, di: int, texts: list[str]) -> list[dict]:
    blob = "\n".join(t for t in texts if t)
    flat = re.sub(r"\s+", " ", blob)
    leaks = []
    seen = set()
    vals = _doc_values(case, di)
    for v in vals:
        rx = case.value_regex(v)
        hits = []
        if rx:
            hits += list(rx.finditer(blob))
            hits += list(rx.finditer(flat))
        for o in case.active_occurrences(di):
            if o.value_id == v.id and len(o.text.strip()) >= 3:
                hits += list(re.finditer(rf"(?<![\w]){flex_literal(o.text)}(?![\w])", flat))
        for m in hits:
            key = (v.id, m.group(0))
            if key in seen:
                continue
            seen.add(key)
            src = m.string
            leaks.append({"label": v.label, "value": v.display, "found": m.group(0),
                          "context": src[max(0, m.start() - 40): m.end() + 40].replace("\n", " ")})
    return leaks


def _labels(case: Case) -> dict[int, str]:
    return {v.id: v.label for v in case.values.values()}


def build_output(case: Case, di: int) -> bytes:
    doc = case.docs[di]
    occs = case.active_occurrences(di)
    labels = _labels(case)
    if isinstance(doc, DocxDoc):
        regs = [(case.value_regex(v), v.label) for v in case.values.values() if v.enabled and v.count]
        regs = [(r, lab) for r, lab in regs if r is not None]
        return doc.apply(occs, labels, case.settings.remove_images, value_regexes=regs)
    return doc.apply(occs, labels, case.settings.remove_images)


def save_document(case: Case, di: int, out_dir: str | Path, overwrite: bool = False) -> SaveResult:
    doc = case.docs[di]
    out_dir = Path(out_dir)
    data = build_output(case, di)
    texts = doc.extract_for_check(data)
    leaks = find_leaks(case, di, texts)
    if leaks and hasattr(doc, "fix"):
        data = doc.fix(data, leaks)
        texts = doc.extract_for_check(data)
        leaks = find_leaks(case, di, texts)
    name = case.anonymize_filename(doc.name) + doc.output_ext()
    res = SaveResult(name=name, ok=not leaks, checked_values=len(_doc_values(case, di)), leaks=leaks)
    if leaks:
        res.message = ("Súbor sa neuložil: v anonymizovanej kópii sa stále našiel údaj "
                       f"„{leaks[0]['found']}“ ({leaks[0]['label']}).")
        return res
    out_dir.mkdir(parents=True, exist_ok=True)
    target = out_dir / name
    if target.exists() and not overwrite:
        k = 2
        while (out_dir / f"{Path(name).stem} {k}{doc.output_ext()}").exists():
            k += 1
        target = out_dir / f"{Path(name).stem} {k}{doc.output_ext()}"
    target.write_bytes(data)
    res.out_path = str(target)
    res.name = target.name
    return res


CAT_BY_KEY = {c.value: c for c in Cat}
