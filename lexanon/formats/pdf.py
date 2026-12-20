"""PDF: true redaction (text and image pixels removed), scans via OCR, metadata scrubbed."""
from __future__ import annotations

import base64
import re

import pymupdf as fitz

from ..model import Occurrence
from ..text import flex_literal
from .common import MONO_FONT, BaseDoc, UserError, occurrence_is_ocr, occurrence_rects, snap_to_ink, unit_text
from .ocr import CharBox, chars_from_rawdict, fast_tessdata, orientation_score
from .pool import DPI, render, run_jobs, to_chars

SCAN_IMAGE_SHARE = 0.5      # page counts as a scan when an image covers this much of it ...
SCAN_MAX_VISIBLE = 40       # ... and it has fewer visible characters than this
OCR_MIN_W, OCR_MIN_H = 50, 12   # an image smaller than this (points) cannot hold a readable line: not OCRed
VECTOR_MIN_PATHS = 300      # a page with little text but this many drawings probably has text as outlines
SNAP_DPI = 200
OCR_PAD = 1.5               # OCR boxes are approximate: redact a little more around them


def _image_share(page: fitz.Page) -> tuple[float, bool]:
    """(share of the page covered by the biggest image, whether any image is big enough to hold text)"""
    area = abs(page.rect)
    if not area:
        return 0.0, False
    biggest, readable = 0.0, False
    for info in page.get_image_info():
        r = fitz.Rect(info["bbox"]) & page.rect
        if r.is_empty:
            continue
        biggest = max(biggest, abs(r) / area)
        if max(r.width, r.height) >= OCR_MIN_W and min(r.width, r.height) >= OCR_MIN_H:
            readable = True
    return biggest, readable


def page_kind(page: fitz.Page) -> str:
    """scan: the page is a picture (OCR everything); vector: little text but many drawings (text may be outlines,
    OCR everything); mixed: real text plus pictures that may contain text (OCR the pictures); text: nothing to OCR."""
    biggest, readable = _image_share(page)
    visible = _visible_chars(page)
    if biggest >= SCAN_IMAGE_SHARE and visible < SCAN_MAX_VISIBLE:
        return "scan"
    if visible < SCAN_MAX_VISIBLE:
        try:
            if len(page.get_cdrawings()) >= VECTOR_MIN_PATHS:
                return "vector"
        except Exception:
            pass
    return "mixed" if readable else "text"


def _visible_chars(page: fitz.Page) -> int:
    n = 0
    for sp in page.get_texttrace():
        if sp.get("type") != 3 and sp.get("opacity", 1) > 0:
            n += sum(1 for ch in sp["chars"] if chr(ch[0]).strip())
    return n


def _merge_bands(bands: list[fitz.Rect]) -> list[fitz.Rect]:
    out: list[fitz.Rect] = []
    for b in sorted(bands, key=lambda r: r.y0):
        if out and b.y0 <= out[-1].y1:
            out[-1] = out[-1] | b
        else:
            out.append(fitz.Rect(b))
    return out


def _make_upright(doc: fitz.Document, pno: int, angle: int) -> None:
    """Replace a scanned page by its upright rendering (same look, rotation 0)."""
    from io import BytesIO
    img = render(doc[pno])
    if angle:
        img = img.rotate(angle, expand=True)
    buf = BytesIO()
    img.save(buf, format="JPEG", quality=88)
    w, h = img.width * 72 / DPI, img.height * 72 / DPI
    page = doc.new_page(pno, width=w, height=h)
    page.insert_image(page.rect, stream=buf.getvalue())
    doc.delete_page(pno + 1)


class PdfDoc(BaseDoc):
    kind = "pdf"

    def __init__(self, name: str, data: bytes, progress=None):
        self.name = name
        self.warnings: list[str] = []
        try:
            doc = fitz.open(stream=data, filetype="pdf")
        except Exception as ex:
            raise UserError("Súbor sa nedá otvoriť ako PDF. Môže byť poškodený.") from ex
        if doc.needs_pass:
            raise UserError("PDF je chránené heslom. Otvorte ho, uložte bez hesla a skúste znova.")
        if doc.is_encrypted:
            doc.authenticate("")
        # Flatten form fields and annotations into page content so their text is found and redacted.
        try:
            doc.bake(annots=True, widgets=True)
        except Exception:
            self.warnings.append("Formulárové polia sa nepodarilo zlúčiť so stránkou.")
        if doc.embfile_count():
            self.warnings.append("PDF obsahovalo prílohy. Boli odstránené.")
        self.work = doc.tobytes(garbage=3, deflate=True)
        doc = fitz.open(stream=self.work, filetype="pdf")
        self.page_count = len(doc)
        self.page_kind: list[str] = []
        self.chars: list[list[CharBox]] = [[] for _ in range(len(doc))]
        jobs = []
        for pno, page in enumerate(doc):
            kind = page_kind(page)
            if kind in ("scan", "vector"):
                jobs.append(("scan", pno, {}))
            elif kind == "mixed":
                jobs.append(("mixed", pno, {}))
            else:
                self.chars[pno] = chars_from_rawdict(page.get_text("rawdict", sort=True))
            self.page_kind.append(kind)
        if jobs and progress:
            progress(f"Rozpoznávam text v {name} (strany: {len(jobs)})", 0.0)
        done = run_jobs(self.work, jobs, (lambda k, n: progress(f"Rozpoznávam text v {name}: {k} z {n}", k / n))
                        if progress else None)
        turned = []
        for r in done:
            self.chars[r["pno"]] = to_chars(r["chars"])
            if self.page_kind[r["pno"]] in ("scan", "vector") and (r["angle"] or doc[r["pno"]].rotation):
                turned.append((r["pno"], r["angle"]))
        if turned:
            # Store sideways or rotated scans upright, so OCR positions match the page 1:1.
            for pno, angle in turned:
                _make_upright(doc, pno, angle)
            self.work = doc.tobytes(garbage=3, deflate=True)
            self.warnings.append("Niektoré naskenované strany boli otočené, aby sa dal prečítať text.")
        self.units = [unit_text(ch) for ch in self.chars]
        if "scan" in self.page_kind:
            self.warnings.append("Niektoré strany sú skeny, text bol rozpoznaný automaticky (OCR). Skontrolujte ich pozorne.")
        weak = [pno + 1 for pno, k in enumerate(self.page_kind)
                if k == "scan" and orientation_score(self.units[pno]) < 3]
        if weak:
            self.warnings.append("Na stranách " + ", ".join(map(str, weak)) + " sa text nepodarilo spoľahlivo prečítať. "
                                 "Skontrolujte ich ručne a údaje označte sami.")
        self.check_chars: dict[int, list[list[CharBox]]] = {}
        self._bands: dict[int, list[fitz.Rect]] = {}
        self._masks: dict[int, list[tuple]] = {}

    # ------------------------------------------------------------------ preview

    def page_image(self, pno: int, zoom: float = 1.6) -> dict:
        doc = fitz.open(stream=self.work, filetype="pdf")
        page = doc[pno]
        pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False)
        return {"png": base64.b64encode(pix.tobytes("png")).decode(), "w": page.rect.width, "h": page.rect.height}

    def _gray(self, pno: int):
        """Page rendering used to fit OCR boxes to the ink (cached)."""
        cache = self.__dict__.setdefault("_gray_cache", {})
        if pno not in cache:
            import numpy as np
            doc = fitz.open(stream=self.work, filetype="pdf")
            pix = doc[pno].get_pixmap(dpi=SNAP_DPI, colorspace=fitz.csGRAY, alpha=False)
            cache[pno] = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.stride)[:, :pix.width]
        return cache[pno]

    def rects(self, o: Occurrence) -> list[tuple[float, float, float, float]]:
        """Redaction rectangles of one occurrence, in page points. Exact for real text; for text read by OCR
        fitted to the ink and padded, since OCR positions are estimates."""
        rs = occurrence_rects(self.chars[o.unit], o)
        if not occurrence_is_ocr(self.chars[o.unit], o):
            return rs
        g = self._gray(o.unit)
        f = SNAP_DPI / 72
        out = []
        for r in rs:
            x0, y0, x1, y1 = snap_to_ink(g, r, f)
            out.append((x0 - OCR_PAD, y0 - OCR_PAD, x1 + OCR_PAD, y1 + OCR_PAD))
        return out

    def boxes(self, occs: list[Occurrence]) -> list[dict]:
        out = []
        for o in occs:
            for i, (x0, y0, x1, y1) in enumerate(self.rects(o)):
                out.append({"page": o.unit, "x": x0, "y": y0, "w": x1 - x0, "h": y1 - y0, "value_id": o.value_id,
                            "first": i == 0})
        return out

    # ------------------------------------------------------------------ write

    def apply(self, occs: list[Occurrence], labels: dict[int, str], remove_images: bool = False) -> bytes:
        doc = fitz.open(stream=self.work, filetype="pdf")
        by_page: dict[int, list[Occurrence]] = {}
        for o in occs:
            by_page.setdefault(o.unit, []).append(o)
        label_spots: dict[int, list[tuple[fitz.Rect, str]]] = {}
        self._bands = {}
        self._masks: dict[int, list[tuple]] = {}
        for pno, page in enumerate(doc):
            rects_here = []
            for o in by_page.get(pno, []):
                rects = [fitz.Rect(r) for r in self.rects(o)]
                for k, r in enumerate(rects):
                    if self.page_kind[pno] != "text":
                        self._masks.setdefault(pno, []).append(tuple(r))
                        self._bands.setdefault(pno, []).append(fitz.Rect(page.rect.x0, r.y0 - r.height, page.rect.x1,
                                                                         r.y1 + r.height))
                    page.add_redact_annot(r, fill=(0, 0, 0))
                    rects_here.append(r)
                    if k == 0:
                        label_spots.setdefault(pno, []).append((r, labels[o.value_id]))
            if remove_images:
                for info in page.get_image_info():
                    page.add_redact_annot(fitz.Rect(info["bbox"]) & page.rect, fill=(0.85, 0.85, 0.85))
            if rects_here or remove_images:
                page.apply_redactions(
                    images=fitz.PDF_REDACT_IMAGE_PIXELS,
                    # text drawn as outlines is line art: remove the glyphs under the boxes too
                    graphics=(fitz.PDF_REDACT_LINE_ART_REMOVE_IF_TOUCHED if self.page_kind[pno] == "vector"
                              else fitz.PDF_REDACT_LINE_ART_NONE),
                    text=fitz.PDF_REDACT_TEXT_REMOVE,
                )
            if self.page_kind[pno] == "scan":
                # drop any old (possibly misaligned) hidden text layer from the scanner; ours is added below
                page.add_redact_annot(page.rect)
                page.apply_redactions(images=fitz.PDF_REDACT_IMAGE_NONE, graphics=fitz.PDF_REDACT_LINE_ART_NONE,
                                      text=fitz.PDF_REDACT_TEXT_REMOVE)
        # remove metadata, hidden text, links, attachments, scripts, thumbnails, form fields
        doc.scrub(attached_files=True, clean_pages=True, embedded_files=True, hidden_text=True, javascript=True,
                  metadata=True, redactions=True, redact_images=0, remove_links=True, reset_fields=True,
                  reset_responses=True, thumbnails=True, xml_metadata=True)
        try:
            doc.set_toc([])
        except Exception:
            pass
        for pno, page in enumerate(doc):
            page.insert_font(fontname="lxmono", fontfile=str(MONO_FONT))
            for r, lab in label_spots.get(pno, []):
                fs = max(3.0, min(r.height * 0.72, r.width / (0.6 * max(1, len(lab)) + 0.2)))
                y = r.y0 + (r.height + fs * 0.68) / 2
                page.insert_text((r.x0 + min(2, r.width * 0.05), y), lab, fontname="lxmono", fontsize=fs,
                                 color=(1, 1, 1))
            if self.page_kind[pno] in ("scan", "vector"):
                self._add_text_layer(page, pno, by_page.get(pno, []), labels)
        doc.set_metadata({})
        try:
            doc.subset_fonts()
        except Exception:
            pass
        return doc.tobytes(garbage=4, deflate=True, clean=True)

    def _add_text_layer(self, page: fitz.Page, pno: int, occs: list[Occurrence], labels: dict[int, str]) -> None:
        """Invisible text over a scan so the AI can read it: OCR words, with labels in place of removed data."""
        chars = self.chars[pno]
        cover = [None] * len(chars)
        for o in occs:
            for i in range(o.start, min(o.end, len(chars))):
                cover[i] = o
        i = 0
        done_occ = set()
        while i < len(chars):
            if cover[i] is not None:
                o = cover[i]
                if id(o) not in done_occ and chars[i].box:
                    done_occ.add(id(o))
                    x0, y0, x1, y1 = chars[i].box
                    page.insert_text((x0, y1), labels[o.value_id], fontname="lxmono", fontsize=max(4, (y1 - y0) * 0.8),
                                     render_mode=3)
                i += 1
                continue
            if chars[i].c.isspace() or not chars[i].box:
                i += 1
                continue
            j = i
            word = []
            while j < len(chars) and cover[j] is None and chars[j].box and not chars[j].c.isspace():
                word.append(chars[j])
                j += 1
            x0, y0, _, y1 = word[0].box
            page.insert_text((x0, y1), "".join(c.c for c in word), fontname="lxmono", fontsize=max(4, (y1 - y0) * 0.8),
                             render_mode=3)
            i = j

    # ------------------------------------------------------------------ verification

    def extract_for_check(self, data: bytes, ocr_pages: bool = True) -> list[str]:
        """Everything a reader of the output file could get at. Pages with images are read again by OCR:
        the whole page with the second (fast) model, and every line that had a redaction with the main one."""
        doc = fitz.open(stream=data, filetype="pdf")
        texts: list[str] = []
        self.check_chars = {}
        if ocr_pages:
            jobs = []
            for pno in range(len(doc)):
                kind = self.page_kind[pno] if pno < len(self.page_kind) else "scan"
                if kind == "text" and page_kind(doc[pno]) == "text":
                    continue   # no pictures and real text: the text extraction below sees everything
                mask = self._masks.get(pno, [])
                jobs.append(("scan", pno, {"tess": fast_tessdata(), "probe": False, "mask": mask})
                            if kind in ("scan", "vector")
                            else ("mixed", pno, {"tess": fast_tessdata(), "full": True}))
                for band in _merge_bands(self._bands.get(pno, [])):
                    jobs.append(("clip", pno, {"rect": tuple(band & doc[pno].rect), "mask": mask}))
            for r in run_jobs(data, jobs):
                ch = to_chars(r["chars"])
                self.check_chars.setdefault(r["pno"], []).append(ch)
                texts.append(unit_text(ch))
        for pno, page in enumerate(doc):
            texts.append(page.get_text("text"))
            for a in page.annots() or []:
                texts.append(str(a.info))
        texts.append(str(doc.metadata))
        texts.append(doc.get_xml_metadata() or "")
        texts.append(" ".join(str(x) for x in doc.get_toc()))
        for xref in range(1, doc.xref_length()):
            try:
                obj = doc.xref_object(xref, compressed=False)
                texts.append(obj)
                for hx in re.findall(r"<(FEFF[0-9A-Fa-f]+)>", obj):
                    try:
                        texts.append(bytes.fromhex(hx).decode("utf-16", "ignore"))
                    except ValueError:
                        pass
                if doc.xref_is_stream(xref) and not doc.xref_is_image(xref) and not doc.xref_is_font(xref):
                    raw = doc.xref_stream(xref) or b""
                    texts.append(raw.decode("latin-1", "ignore"))
                    if raw[:2] in (b"\xfe\xff", b"\xff\xfe"):
                        texts.append(raw.decode("utf-16", "ignore"))
            except Exception:
                continue
        if doc.embfile_count():
            texts.append("EMBEDDED-FILES-PRESENT")
        return texts

    def fix(self, data: bytes, leaks: list[dict]) -> bytes:
        """Second pass: black out what the leak check still found, by text search and by the check's OCR."""
        doc = fitz.open(stream=data, filetype="pdf")
        found = {lk["found"] for lk in leaks if lk["found"].strip()}
        for pno, page in enumerate(doc):
            rects = [r for f in found for r in page.search_for(f)]
            for ch in self.check_chars.get(pno, []):
                txt = unit_text(ch)
                for f in found:
                    for m in re.finditer(flex_literal(f), txt):
                        for x in occurrence_rects(ch, Occurrence(pno, m.start(), m.end(), -1, m.group(0))):
                            x = snap_to_ink(self._gray(pno), x, SNAP_DPI / 72)
                            rects.append(fitz.Rect(x) + (-OCR_PAD, -OCR_PAD, OCR_PAD, OCR_PAD))
            for r in rects:
                page.add_redact_annot(r, fill=(0, 0, 0))
                if self.page_kind[pno] != "text":
                    self._masks.setdefault(pno, []).append(tuple(r))
                    self._bands.setdefault(pno, []).append(fitz.Rect(page.rect.x0, r.y0 - r.height, page.rect.x1,
                                                                     r.y1 + r.height))
            if rects:
                page.apply_redactions(images=fitz.PDF_REDACT_IMAGE_PIXELS,
                                      graphics=(fitz.PDF_REDACT_LINE_ART_REMOVE_IF_TOUCHED
                                                if self.page_kind[pno] == "vector" else fitz.PDF_REDACT_LINE_ART_NONE),
                                      text=fitz.PDF_REDACT_TEXT_REMOVE)
        return doc.tobytes(garbage=4, deflate=True, clean=True)

    def output_ext(self) -> str:
        return ".pdf"
