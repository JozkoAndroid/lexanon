"""Self-test of a packaged build: `Lexanon.exe --selftest <report.json>`.

Runs the real pipeline without a window on two generated documents (a text PDF and a scanned page that needs
OCR in worker processes), then reads the saved outputs back. The build pipeline refuses to make an installer
unless this passes inside the frozen app, so a missing model, missing OCR data or a broken multiprocessing
setup can never ship."""
from __future__ import annotations

import io
import json
import sys
import tempfile
import time
import traceback
from pathlib import Path

TEXT = ("Kúpna zmluva\n"
        "Predávajúci: Ján Novák, nar. 12. 3. 1978, r. č. 780312/1235,\n"
        "trvale bytom Hlavná 12, 811 01 Bratislava, IBAN SK31 1200 0000 1987 4263 7541.\n"
        "Kupujúca: Mária Kováčová, tel. +421 905 123 456.")
SECRETS = ["Novák", "Kováčová", "780312/1235", "Hlavná 12", "905 123 456", "1987 4263 7541"]


def _pdfs() -> tuple[bytes, bytes]:
    import pymupdf as fitz
    from ..formats.common import FONT_DIR
    font = str(FONT_DIR / "IBMPlexSerif-Regular.ttf")
    doc = fitz.open()
    page = doc.new_page()
    page.insert_font(fontname="plex", fontfile=font)
    page.insert_text((60, 90), TEXT, fontname="plex", fontsize=11, lineheight=1.5)
    text_pdf = doc.tobytes()
    pix = doc[0].get_pixmap(dpi=200)            # the same page as a scan: image only, no text layer
    scan = fitz.open()
    for _ in range(2):                          # two pages, so OCR runs in worker processes
        sp = scan.new_page(width=page.rect.width, height=page.rect.height)
        sp.insert_image(sp.rect, stream=pix.tobytes("png"))
    return text_pdf, scan.tobytes()


def _plain_text(data: bytes) -> str:
    import pymupdf as fitz
    from ..formats.ocr import ocr_image
    from PIL import Image
    doc = fitz.open(stream=data, filetype="pdf")
    out = []
    for page in doc:
        out.append(page.get_text())
        img = Image.open(io.BytesIO(page.get_pixmap(dpi=300).tobytes("png")))
        out.append("".join(c.c for c in ocr_image(img)))   # what a person (or an AI) could read on the page
    return "\n".join(out)


def run(report: str) -> int:
    import os
    os.environ["LEXANON_WORKERS"] = "2"     # always exercise the worker processes, whatever the CPU count
    t0 = time.time()
    res: dict = {"ok": False, "steps": []}
    try:
        from ..detect import ner
        from ..engine import Case
        from ..formats.ocr import tessdata_dir, fast_tessdata
        from ..service import open_document, save_document

        model = ner.get_model()
        res["steps"].append({"model": bool(model), "tessdata": tessdata_dir(), "fast": fast_tessdata()})
        if not model:
            raise RuntimeError("NER model missing")
        text_pdf, scan_pdf = _pdfs()
        case = Case()
        case.docs.append(open_document("zmluva Novák.pdf", text_pdf))
        case.docs.append(open_document("sken.pdf", scan_pdf))
        case.analyze()
        found = sorted(v.display for v in case.values.values() if v.count)
        res["steps"].append({"found": found})
        with tempfile.TemporaryDirectory() as tmp:
            for di in range(len(case.docs)):
                sr = save_document(case, di, tmp)
                data = Path(sr.out_path).read_bytes() if sr.ok else b""
                readable = _plain_text(data).replace(" ", "") if data else ""
                left = [s for s in SECRETS if data and s.replace(" ", "") in readable]
                res["steps"].append({"file": sr.name, "saved": sr.ok, "leaks": sr.leaks[:3], "readable_secrets": left})
                if not sr.ok or left:
                    raise RuntimeError(f"{sr.name}: not clean")
        missing = [s for s in ("Ján Novák", "Mária Kováčová") if s not in found]
        if missing:
            raise RuntimeError(f"not detected: {missing}")
        from ..formats.pool import STATS
        res["steps"].append({"ocr_pool": dict(STATS), "cpus": os.cpu_count()})
        if STATS["fallback"] or not STATS["parallel"]:
            raise RuntimeError("OCR worker processes did not run (see lexanon.log)")
        res["ok"] = True
    except Exception:
        res["error"] = traceback.format_exc()
    res["seconds"] = round(time.time() - t0, 1)
    Path(report).write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    sys.exit(run(sys.argv[1] if len(sys.argv) > 1 else "selftest.json"))
