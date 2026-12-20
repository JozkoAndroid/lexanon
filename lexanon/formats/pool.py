"""OCR of PDF pages, spread over worker processes when there are several pages (OCR is the slow part)."""
from __future__ import annotations

import os
from concurrent.futures import ProcessPoolExecutor, as_completed
from multiprocessing import get_context

import pymupdf as fitz
from PIL import Image

from .ocr import LANGS, CharBox, chars_from_rawdict, fast_tessdata, ocr_image, probe_angle, tessdata_dir

DPI = 300
PX = 72 / DPI   # rendered pixel -> PDF point

_DOC: fitz.Document | None = None


def render(page: fitz.Page, dpi: int = DPI, clip: fitz.Rect | None = None) -> Image.Image:
    pix = page.get_pixmap(dpi=dpi, clip=clip, alpha=False)
    return Image.frombytes("RGB", (pix.width, pix.height), pix.samples)


def _scaled(chars: list[CharBox], f: float, dx: float = 0.0, dy: float = 0.0) -> list[tuple]:
    out = []
    for c in chars:
        b = c.box
        out.append((c.c, None if b is None else (dx + b[0] * f, dy + b[1] * f, dx + b[2] * f, dy + b[3] * f), c.ocr))
    return out


def _mask(img: Image.Image, rects: list) -> None:
    """Blank already-redacted areas before a check read. MuPDF has destroyed the pixels under them;
    what remains there is our black box and label, which only slows the OCR down (inverted text)."""
    from PIL import ImageDraw
    dr = ImageDraw.Draw(img)
    for x0, y0, x1, y1 in rects:
        dr.rectangle((x0 / PX, y0 / PX, x1 / PX, y1 / PX), fill=(255, 255, 255))


def run_job(doc: fitz.Document, job: tuple) -> dict:
    """job = (kind, pno, arg). Returns chars as (char, box-in-page-points) tuples."""
    kind, pno, arg = job
    page = doc[pno]
    if kind == "scan":
        # Whole page is an image: find its orientation, then OCR the upright rendering.
        img = render(page)
        if arg.get("mask"):
            _mask(img, arg["mask"])
        angle = probe_angle(img) if arg.get("probe", True) else 0
        if angle:
            img = img.rotate(angle, expand=True)
        return {"pno": pno, "kind": kind, "angle": angle, "chars": _scaled(ocr_image(img, arg.get("tess")), PX)}
    if kind == "mixed":
        tp = page.get_textpage_ocr(language=LANGS, dpi=DPI, full=arg.get("full", False),
                                   tessdata=arg.get("tess") or tessdata_dir())
        rd = page.get_text("rawdict", textpage=tp, sort=True)
        return {"pno": pno, "kind": kind, "angle": 0, "chars": [(c.c, c.box, c.ocr) for c in chars_from_rawdict(rd)]}
    if kind == "clip":
        r = fitz.Rect(arg["rect"])
        img = render(page, clip=r)
        if arg.get("mask"):
            _mask(img, [(x0 - r.x0, y0 - r.y0, x1 - r.x0, y1 - r.y0) for x0, y0, x1, y1 in arg["mask"]])
        return {"pno": pno, "kind": kind, "angle": 0, "chars": _scaled(ocr_image(img, arg.get("tess")), PX, r.x0, r.y0)}
    raise ValueError(kind)


def _init(data: bytes) -> None:
    global _DOC
    _DOC = fitz.open(stream=data, filetype="pdf")


def _worker(job: tuple) -> dict:
    assert _DOC is not None
    return run_job(_DOC, job)


STATS = {"parallel": 0, "fallback": 0}     # read by the self-test of packaged builds


def workers_for(n_jobs: int) -> int:
    forced = os.environ.get("LEXANON_WORKERS", "")   # only the self-test sets this (CI runners have 2 CPUs)
    if forced.isdigit():
        return max(1, min(n_jobs, int(forced)))
    cpus = os.cpu_count() or 1
    return max(1, min(n_jobs, cpus - 1, 4))


def run_jobs(data: bytes, jobs: list[tuple], progress=None) -> list[dict]:
    """Run OCR jobs on the PDF given as bytes. Parallel when it pays off, sequential as a fallback."""
    results: list[dict] = []
    n = workers_for(len(jobs))
    if n >= 2:
        try:
            with ProcessPoolExecutor(max_workers=n, mp_context=get_context("spawn"),
                                     initializer=_init, initargs=(data,)) as ex:
                futs = [ex.submit(_worker, j) for j in jobs]
                for k, f in enumerate(as_completed(futs)):
                    results.append(f.result())
                    if progress:
                        progress(k + 1, len(jobs))
            STATS["parallel"] += 1
            return results
        except Exception:
            import logging
            logging.getLogger("lexanon").exception("parallel OCR failed, continuing in one process")
            STATS["fallback"] += 1
            results = []   # e.g. processes not allowed: do it here instead
    doc = fitz.open(stream=data, filetype="pdf")
    for k, j in enumerate(jobs):
        results.append(run_job(doc, j))
        if progress:
            progress(k + 1, len(jobs))
    return results


def to_chars(rows: list[tuple]) -> list[CharBox]:
    return [CharBox(*r) for r in rows]

