"""Shared helpers for format handlers."""
from __future__ import annotations

from pathlib import Path

from ..model import Occurrence
from .ocr import CharBox

FONT_DIR = Path(__file__).resolve().parents[1] / "ui" / "fonts"
MONO_FONT = FONT_DIR / "IBMPlexMono-Regular.ttf"


class UserError(Exception):
    """An error whose message is shown to the user as is (Slovak)."""


def unit_text(chars: list[CharBox]) -> str:
    return "".join(c.c for c in chars)


def occurrence_is_ocr(chars: list[CharBox], occ: Occurrence) -> bool:
    return any(chars[i].ocr for i in range(occ.start, min(occ.end, len(chars))) if chars[i].box)


def occurrence_rects(chars: list[CharBox], occ: Occurrence) -> list[tuple[float, float, float, float]]:
    """Rectangles (one per text line) covering the characters of an occurrence."""
    boxes = [chars[i].box for i in range(occ.start, min(occ.end, len(chars))) if chars[i].box and not chars[i].c.isspace()]
    rects: list[list[float]] = []
    for x0, y0, x1, y1 in boxes:
        if rects:
            r = rects[-1]
            same_line = abs(((y0 + y1) / 2) - ((r[1] + r[3]) / 2)) < max(2.0, (r[3] - r[1]) * 0.5) and x0 >= r[0] - 2
            if same_line:
                r[0], r[1], r[2], r[3] = min(r[0], x0), min(r[1], y0), max(r[2], x1), max(r[3], y1)
                continue
        rects.append([x0, y0, x1, y1])
    return [tuple(r) for r in rects]  # type: ignore[misc]


INK = 150   # grey level below which a pixel counts as ink


def snap_to_ink(gray, rect: tuple[float, float, float, float], scale: float = 1.0) -> tuple[float, float, float, float]:
    """OCR character boxes are estimates and often stop short of the last letter. Extend a box left and
    right to the end of the ink it touches (stops at the first gap wider than a letter gap).
    gray: numpy uint8 array of the rendered page/image; scale: its pixels per unit of rect."""
    x0, y0, x1, y1 = (v * scale for v in rect)
    h = max(1.0, y1 - y0)
    H, W = gray.shape
    ya, yb = int(max(0, y0 + 0.2 * h)), int(min(H, y1 - 0.2 * h))
    if yb <= ya:
        return rect
    lim, gap = 0.8 * h, max(2, int(0.1 * h))
    lo, hi = max(0, int(x0 - lim)), min(W, int(x1 + lim) + 1)
    if hi <= lo:
        return rect
    cols = (gray[ya:yb, lo:hi] < INK).any(axis=0)
    nx1, run, x = x1, 0, int(x1)
    while lo <= x < hi:
        if cols[x - lo]:
            nx1, run = x + 1, 0
        else:
            run += 1
            if run >= gap:
                break
        x += 1
    nx0, run, x = x0, 0, int(x0) - 1
    while lo <= x < hi:
        if cols[x - lo]:
            nx0, run = x, 0
        else:
            run += 1
            if run >= gap:
                break
        x -= 1
    return (min(x0, nx0) / scale, y0 / scale, max(x1, nx1) / scale, y1 / scale)


class BaseDoc:
    kind = "base"
    name: str
    units: list[str]
    warnings: list[str]

    @property
    def full_text(self) -> str:
        return "\n".join(self.units)

    @property
    def stem(self) -> str:
        return Path(self.name).stem
