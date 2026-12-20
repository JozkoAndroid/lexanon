"""Photos and scans saved as pictures (JPG, PNG, TIFF, HEIC from phones...)."""
from __future__ import annotations

import base64
import io
import re

from PIL import Image, ImageDraw, ImageFont, ImageOps

from ..model import Occurrence
from ..text import flex_literal
from .common import MONO_FONT, BaseDoc, UserError, occurrence_rects, snap_to_ink, unit_text
from .ocr import CharBox, ocr_image, ocr_image_any_rotation, orientation_score

try:  # iPhone photos
    import pillow_heif

    pillow_heif.register_heif_opener()
except Exception:  # pragma: no cover
    pass

Image.MAX_IMAGE_PIXELS = 200_000_000


def load_image(data: bytes) -> tuple[Image.Image, str]:
    try:
        img = Image.open(io.BytesIO(data))
        fmt = (img.format or "PNG").upper()
        img.load()
    except Exception as ex:
        raise UserError("Obrázok sa nedá otvoriť. Môže byť poškodený alebo v nepodporovanom formáte.") from ex
    img = ImageOps.exif_transpose(img)  # photos from phones carry their rotation in EXIF
    if img.mode in ("RGBA", "LA", "P"):
        img = img.convert("RGBA")
        bg = Image.new("RGB", img.size, "white")
        bg.paste(img, mask=img.split()[-1])
        img = bg
    else:
        img = img.convert("RGB")
    return img, fmt


class ImageDoc(BaseDoc):
    kind = "image"

    def __init__(self, name: str, data: bytes, progress=None):
        self.name = name
        self.warnings: list[str] = []
        if progress:
            progress(f"Rozpoznávam text na obrázku {name}", 0.1)
        img, self.fmt = load_image(data)
        img, chars, angle = ocr_image_any_rotation(img)
        self.img = img
        self.angle = angle
        if angle:
            self.warnings.append("Fotka bola otočená, aby sa dal prečítať text.")
        self.chars: list[list[CharBox]] = [chars]
        self.units = [unit_text(chars)]
        if len(self.units[0].strip()) < 20 or orientation_score(self.units[0]) < 3:
            self.warnings.append("Text na obrázku sa nepodarilo spoľahlivo prečítať. Skontrolujte, či je fotka ostrá, "
                                 "a údaje prípadne označte sami.")
        self.warnings.append("Text z fotky bol rozpoznaný automaticky (OCR). Skontrolujte výsledok pozorne.")
        self.page_count = 1

    def page_image(self, pno: int = 0, max_w: int = 1400) -> dict:
        im = self.img
        if im.width > max_w:
            im = im.resize((max_w, int(im.height * max_w / im.width)))
        buf = io.BytesIO()
        im.save(buf, format="JPEG", quality=85)
        return {"jpg": base64.b64encode(buf.getvalue()).decode(), "w": self.img.width, "h": self.img.height}

    def _gray_img(self):
        if getattr(self, "_gray", None) is None:
            import numpy as np
            self._gray = np.asarray(self.img.convert("L"))
        return self._gray

    def rects(self, o: Occurrence) -> list[tuple[float, float, float, float]]:
        return [snap_to_ink(self._gray_img(), r) for r in occurrence_rects(self.chars[0], o)]

    def boxes(self, occs: list[Occurrence]) -> list[dict]:
        out = []
        for o in occs:
            for i, (x0, y0, x1, y1) in enumerate(self.rects(o)):
                out.append({"page": 0, "x": x0, "y": y0, "w": x1 - x0, "h": y1 - y0, "value_id": o.value_id, "first": i == 0})
        return out

    def apply(self, occs: list[Occurrence], labels: dict[int, str], remove_images: bool = False,
              out_format: str | None = None, keep_orientation: bool = False) -> bytes:
        im = self.img.copy()
        dr = ImageDraw.Draw(im)
        pad = max(2, int(im.width / 600))
        for o in occs:
            for k, (x0, y0, x1, y1) in enumerate(self.rects(o)):
                box = (x0 - pad, y0 - pad, x1 + pad, y1 + pad)
                dr.rectangle(box, fill=(0, 0, 0))
                if k == 0:
                    lab = labels[o.value_id]
                    h = box[3] - box[1]
                    w = box[2] - box[0]
                    size = int(max(8, min(h * 0.7, w / (0.62 * max(1, len(lab))))))
                    font = ImageFont.truetype(str(MONO_FONT), size)
                    dr.text((box[0] + pad, box[1] + (h - size) / 2 - size * 0.1), lab, fill=(255, 255, 255), font=font)
        if keep_orientation and self.angle:
            im = im.rotate(-self.angle, expand=True)
        buf = io.BytesIO()
        if out_format:
            im.save(buf, format=out_format)
        elif self.fmt in ("JPEG", "JPG", "MPO", "HEIF", "HEIC", "AVIF", "WEBP"):
            im.save(buf, format="JPEG", quality=92, optimize=True)   # no EXIF, no GPS, no camera data
        else:
            im.save(buf, format="PNG", optimize=True)
        return buf.getvalue()

    def output_ext(self) -> str:
        return ".jpg" if self.fmt in ("JPEG", "JPG", "MPO", "HEIF", "HEIC", "AVIF", "WEBP") else ".png"

    def extract_for_check(self, data: bytes, ocr_pages: bool = True) -> list[str]:
        im = Image.open(io.BytesIO(data))
        texts = []
        exif = im.getexif()
        if len(exif):
            texts.append("EXIF:" + " ".join(str(v) for v in exif.values()))
        texts.extend(str(v) for k, v in im.info.items() if isinstance(v, (str, bytes)) and k not in ("dpi",))
        im = im.convert("RGB")
        self.check_chars = []
        if ocr_pages:
            ch = ocr_image(im)
            self.check_chars = [ch]
            texts.append(unit_text(ch))
        return texts

    def fix(self, data: bytes, leaks: list[dict]) -> bytes:
        """Second pass: black out what the leak check's OCR still read on the output image."""
        im = Image.open(io.BytesIO(data)).convert("RGB")
        dr = ImageDraw.Draw(im)
        pad = max(2, int(im.width / 600))
        for ch in self.check_chars:
            txt = unit_text(ch)
            for f in {lk["found"] for lk in leaks if lk["found"].strip()}:
                for m in re.finditer(flex_literal(f), txt):
                    o = Occurrence(0, m.start(), m.end(), -1, m.group(0))
                    for x0, y0, x1, y1 in (snap_to_ink(self._gray_img(), r) for r in occurrence_rects(ch, o)):
                        dr.rectangle((x0 - pad, y0 - pad, x1 + pad, y1 + pad), fill=(0, 0, 0))
        buf = io.BytesIO()
        if self.output_ext() == ".jpg":
            im.save(buf, format="JPEG", quality=92, optimize=True)
        else:
            im.save(buf, format="PNG", optimize=True)
        return buf.getvalue()
