"""Runs every synthetic case through the full pipeline and checks the saved file independently.

    python tests/evaluate.py          -> report
    pytest tests/test_pipeline.py     -> same checks as tests
"""
from __future__ import annotations

import io
import re
import sys
import tempfile
import time
import zipfile
from pathlib import Path

import pymupdf as fitz
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from gen_docs import CASES  # noqa: E402
from lexanon.engine import Case  # noqa: E402
from lexanon.formats.ocr import LANGS, ocr_image, tessdata_dir  # noqa: E402
from lexanon.formats.common import unit_text  # noqa: E402
from lexanon.service import open_document, save_document  # noqa: E402
from lexanon.text import fold  # noqa: E402


def independent_text(path: Path) -> str:
    """Read the output like an outsider would: all text, plus OCR of everything that is a picture."""
    data = path.read_bytes()
    ext = path.suffix.lower()
    out = []
    if ext == ".pdf":
        doc = fitz.open(stream=data, filetype="pdf")
        for page in doc:
            out.append(page.get_text())
            if page.get_images():
                tp = page.get_textpage_ocr(language=LANGS, dpi=300, full=True, tessdata=tessdata_dir())
                out.append(page.get_text(textpage=tp))
        out.append(str(doc.metadata))
    elif ext == ".docx":
        z = zipfile.ZipFile(io.BytesIO(data))
        for n in z.namelist():
            raw = z.read(n)
            if n.endswith((".xml", ".rels")):
                s = raw.decode("utf-8", "ignore")
                out.append(re.sub(r"<[^>]+>", "", s))        # text without tags (catches text split over runs)
                out.append(s)
            elif n.startswith("word/media/"):
                try:
                    out.append(unit_text(ocr_image(Image.open(io.BytesIO(raw)).convert("RGB"))))
                except Exception:
                    pass
    else:
        im = Image.open(io.BytesIO(data))
        out.append(" ".join(str(v) for v in im.getexif().values()))
        out.append(unit_text(ocr_image(im.convert("RGB"))))
    return "\n".join(out)


def present(needle: str, hay_folded: str) -> bool:
    n = re.sub(r"\s+", r"\\s*", re.escape(fold(needle)).replace("\\ ", " "))
    return re.search(rf"(?<![a-z0-9]){n}(?![a-z0-9])", hay_folded) is not None


def run(verbose: bool = True) -> dict:
    results = {}
    tmp = Path(tempfile.mkdtemp())
    for name, fn, must_go, must_stay in CASES:
        t0 = time.time()
        case = Case()
        doc = open_document(name, fn())
        case.docs.append(doc)
        case.analyze()
        res = save_document(case, 0, tmp)
        dt = time.time() - t0
        if not res.ok:
            results[name] = {"saved": False, "message": res.message, "leaks": res.leaks, "secs": dt}
            if verbose:
                print(f"\n## {name}: NOT SAVED ({dt:.1f}s) {res.message}")
                for lk in res.leaks[:8]:
                    print("   leak:", lk)
            continue
        hay = re.sub(r"\s+", " ", fold(independent_text(Path(res.out_path))))
        missed = [g for g in must_go if present(g, hay)]
        lost = [s for s in must_stay if not present(s, hay)]
        results[name] = {"saved": True, "out": res.name, "missed": missed, "over": lost, "secs": dt,
                         "values": len(case.values)}
        if verbose:
            print(f"\n## {name} -> {res.name} ({dt:.1f}s, {len(case.values)} values)")
            print(f"   leaked: {missed or 'none'}")
            print(f"   over-redacted: {lost or 'none'}")
            for v in sorted(case.values.values(), key=lambda v: v.order_key):
                flag = "" if v.enabled else " [OFF]"
                print(f"     {v.label:<22} {v.display!r:<40} x{v.count} {v.confidence} {sorted(v.sources)}{flag}")
    return results


if __name__ == "__main__":
    r = run()
    leaked = sum(len(v.get("missed", [])) for v in r.values())
    unsaved = sum(1 for v in r.values() if not v["saved"])
    print(f"\nTOTAL leaked items: {leaked}, files refused: {unsaved}")
