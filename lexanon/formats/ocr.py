"""OCR through the Tesseract engine built into PyMuPDF. Needs only the language files."""
from __future__ import annotations

import io
import re
import sys
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import pymupdf as fitz
from PIL import Image, ImageFilter, ImageOps

from ..text import clean_char

LANGS = "slk+ces+deu+eng"


def tessdata_dir() -> str:
    cands = []
    if getattr(sys, "frozen", False):
        cands.append(Path(sys._MEIPASS) / "tessdata")  # type: ignore[attr-defined]
    cands.append(Path(__file__).resolve().parents[2] / "vendor" / "tessdata")
    for c in cands:
        if (c / "slk.traineddata").exists():
            return str(c)
    raise RuntimeError("Chýbajú jazykové súbory pre rozpoznávanie textu (tessdata).")


@dataclass
class CharBox:
    c: str
    box: tuple[float, float, float, float] | None   # None = synthetic separator
    ocr: bool = False                               # position is an OCR estimate (not exact)


def chars_from_rawdict(rd: dict, scale: float = 1.0, skip_invisible: bool = False,
                       ocr: bool | None = None) -> list[CharBox]:
    """Flatten a rawdict into chars; lines separated by '\n'. Coordinates multiplied by scale.
    ocr=None: chars count as OCR when MuPDF's OCR font produced them."""
    out: list[CharBox] = []
    for b in rd.get("blocks", []):
        if b.get("type") != 0:
            continue
        for ln in b.get("lines", []):
            line: list[CharBox] = []
            for sp in ln.get("spans", []):
                if skip_invisible and sp.get("alpha", 255) == 0:
                    continue
                is_ocr = ocr if ocr is not None else sp.get("font", "") == "GlyphLessFont"
                for ch in sp.get("chars", []):
                    c = clean_char(ch["c"])
                    if not c:
                        continue
                    x0, y0, x1, y1 = ch["bbox"]
                    line.append(CharBox(c, (x0 * scale, y0 * scale, x1 * scale, y1 * scale), is_ocr))
            if line:
                if out:
                    out.append(CharBox("\n", None))
                out.extend(line)
    return out


def _prep(img: Image.Image) -> tuple[Image.Image, float]:
    """Grayscale, contrast, upscale small photos. Returns image and scale factor applied."""
    g = ImageOps.grayscale(img)
    g = ImageOps.autocontrast(g, cutoff=1)
    scale = 1.0
    if g.width < 2000:
        scale = min(3.0, 2400 / g.width)
        g = g.resize((int(g.width * scale), int(g.height * scale)), Image.LANCZOS)
    g = g.filter(ImageFilter.UnsharpMask(radius=1.5, percent=80, threshold=2))
    return g.convert("RGB"), scale   # the OCR engine ignores single-channel pixmaps


def ocr_image(img: Image.Image, tessdata: str | None = None, langs: str = LANGS) -> list[CharBox]:
    """OCR a PIL image; boxes are returned in the image's own pixel coordinates."""
    g, scale = _prep(img)
    buf = io.BytesIO()
    g.save(buf, format="PNG")
    pix = fitz.Pixmap(buf.getvalue())
    pix.set_dpi(300, 300)
    pdf = fitz.open("pdf", pix.pdfocr_tobytes(language=langs, tessdata=tessdata or tessdata_dir()))
    page = pdf[0]
    to_px = pix.width / page.rect.width / scale
    return chars_from_rawdict(page.get_text("rawdict"), to_px, ocr=True)


def text_quality(chars: list[CharBox]) -> int:
    """Number of plausible words (3+ letters)."""
    s = "".join(c.c for c in chars)
    return len([w for w in s.split() if sum(ch.isalpha() for ch in w) >= 3])


_WORD_RE = re.compile(r"[^\W\d_]{3,}")


@lru_cache(maxsize=1)
def _lexicon() -> frozenset:
    from ..detect.namedata import FIRST_NAMES, SURNAMES
    from .lexicon import WORDS
    return WORDS | {n.lower() for n in FIRST_NAMES} | {n.lower() for n in SURNAMES}


def orientation_score(text: str) -> int:
    """How many real words (frequent words and names) the text has. Sideways or upside-down
    pages give OCR noise that scores near zero, upright text scores high."""
    lex = _lexicon()
    return sum(1 for t in _WORD_RE.findall(text)
               if (t.islower() or t.istitle() or t.isupper()) and t.lower() in lex)


def fast_tessdata() -> str:
    """Smaller, faster OCR models: used for the orientation probe and the second-opinion leak check."""
    p = Path(tessdata_dir()).parent / "tessdata_fast"
    return str(p) if (p / "slk.traineddata").exists() else tessdata_dir()


def _probe_text(img: Image.Image) -> str:
    small = img.copy()
    small.thumbnail((1400, 1400))
    buf = io.BytesIO()
    ImageOps.autocontrast(ImageOps.grayscale(small), cutoff=1).convert("RGB").save(buf, format="PNG")
    pix = fitz.Pixmap(buf.getvalue())
    pix.set_dpi(200, 200)
    pdf = fitz.open("pdf", pix.pdfocr_tobytes(language="slk+deu+eng", tessdata=fast_tessdata()))
    return unit_chars_text(chars_from_rawdict(pdf[0].get_text("rawdict")))


def unit_chars_text(chars: list[CharBox]) -> str:
    return "".join(c.c for c in chars)


UPRIGHT_SCORE = 5


def probe_angle(img: Image.Image) -> int:
    """Rotation (PIL degrees, counter-clockwise) that makes the text upright; 0 when unsure."""
    q0 = orientation_score(_probe_text(img))
    if q0 >= UPRIGHT_SCORE:
        return 0
    best_angle, best_q = 0, q0
    for angle in (90, 270, 180):
        q = orientation_score(_probe_text(img.rotate(angle, expand=True)))
        if q > best_q:
            best_angle, best_q = angle, q
    return best_angle if best_q >= max(UPRIGHT_SCORE, 2 * q0 + 2) else 0


def ocr_image_any_rotation(img: Image.Image) -> tuple[Image.Image, list[CharBox], int]:
    """OCR in the orientation that reads best. Returns (upright image, chars, angle applied)."""
    angle = probe_angle(img)
    if angle:
        img = img.rotate(angle, expand=True)
    return img, ocr_image(img), angle
