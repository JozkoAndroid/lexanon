"""On-device NER (persons, locations) with ONNX Runtime. Optional: the app works without it."""
from __future__ import annotations

import json
import logging
import os
import re
from pathlib import Path

import numpy as np

from ..model import Cat, Mention

log = logging.getLogger(__name__)
WINDOW = 200      # model tokens per window (model max is 512; smaller windows are faster and more accurate)
STRIDE = 150


class NerModel:
    def __init__(self, model_dir: Path):
        import onnxruntime as ort
        from tokenizers import Tokenizer

        self.dir = Path(model_dir)
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = max(1, (os.cpu_count() or 2) - 1)
        opts.log_severity_level = 3
        self.sess = ort.InferenceSession(str(self.dir / "model.onnx"), opts, providers=["CPUExecutionProvider"])
        self.tok = Tokenizer.from_file(str(self.dir / "tokenizer.json"))
        self.tok.no_truncation()
        self.tok.no_padding()
        self.labels = {int(k): v for k, v in json.loads((self.dir / "labels.json").read_text()).items()}

    def _run(self, ids: list[int]) -> np.ndarray:
        arr = np.array([ids], dtype=np.int64)
        logits = self.sess.run(["logits"], {"input_ids": arr, "attention_mask": np.ones_like(arr)})[0][0]
        e = np.exp(logits - logits.max(-1, keepdims=True))
        return e / e.sum(-1, keepdims=True)

    def entities(self, text: str) -> list[tuple[int, int, str, float]]:
        """Return (start, end, type, score) for PER/LOC/ORG spans."""
        if not text.strip():
            return []
        enc = self.tok.encode(text, add_special_tokens=False)
        ids, offs, toks = enc.ids, enc.offsets, enc.tokens
        n = len(ids)
        if n == 0:
            return []
        cls_id = self.tok.token_to_id("[CLS]")
        sep_id = self.tok.token_to_id("[SEP]")
        probs = np.zeros((n, len(self.labels)), dtype=np.float32)
        counts = np.zeros(n, dtype=np.float32)
        start = 0
        while True:
            end = min(n, start + WINDOW)
            p = self._run([cls_id] + ids[start:end] + [sep_id])[1:-1]
            probs[start:end] += p
            counts[start:end] += 1
            if end == n:
                break
            start += STRIDE
        probs /= counts[:, None]
        pred = probs.argmax(-1)

        # merge sub-tokens into words: a word = consecutive tokens without whitespace between them
        spans: list[tuple[int, int, str, float]] = []
        cur = None  # [start, end, type, scores]
        for i in range(n):
            lab = self.labels[int(pred[i])]
            s, e = offs[i]
            if s == e:
                continue
            continues_word = i > 0 and not toks[i].startswith("\u2581")
            if lab == "O":
                if cur and continues_word:   # sub-token of a word that started inside an entity
                    cur[1] = e
                    continue
                if cur:
                    spans.append((cur[0], cur[1], cur[2], float(np.mean(cur[3]))))
                    cur = None
                continue
            bio, typ = lab.split("-", 1)
            if cur and (typ == cur[2]) and (bio == "I" or continues_word):
                cur[1] = e
                cur[3].append(probs[i].max())
            else:
                if cur:
                    spans.append((cur[0], cur[1], cur[2], float(np.mean(cur[3]))))
                cur = [s, e, typ, [probs[i].max()]]
        if cur:
            spans.append((cur[0], cur[1], cur[2], float(np.mean(cur[3]))))
        # trim whitespace/punctuation at the edges
        out = []
        for s, e, t, sc in spans:
            seg = text[s:e]
            ls = len(seg) - len(seg.lstrip(" \t\n,.;:()\"'„“"))
            rs = len(seg) - len(seg.rstrip(" \t\n,.;:()\"'„“"))
            if e - rs > s + ls:
                out.append((s + ls, e - rs, t, sc))
        return out


_MODEL: NerModel | None = None
_TRIED = False


def model_dir() -> Path | None:
    import sys
    cands = []
    if getattr(sys, "frozen", False):
        cands.append(Path(sys._MEIPASS) / "models" / "ner")  # type: ignore[attr-defined]
    here = Path(__file__).resolve().parents[2]
    cands.append(here / "models" / "ner")
    for c in cands:
        if (c / "model.onnx").exists():
            return c
    return None


def get_model() -> NerModel | None:
    global _MODEL, _TRIED
    if _TRIED:
        return _MODEL
    _TRIED = True
    d = model_dir()
    if d:
        try:
            _MODEL = NerModel(d)
        except Exception as ex:  # pragma: no cover
            log.warning("NER model failed to load: %s", ex)
            _MODEL = None
    return _MODEL


def detect_ner(text: str) -> list[Mention]:
    m = get_model()
    if not m:
        return []
    out = []
    for s, e, typ, score in m.entities(text):
        span = text[s:e]
        if typ == "PER":
            conf = "high" if score >= 0.85 else "check"
            # one line at a time: in signature blocks the next line is usually another person
            for pm in re.finditer(r"[^\n]+", span):
                part = pm.group(0).strip()
                if len(part) < 2 or not re.search(r"[A-ZÁČĎÉÍĽĹŇÓÔŘŔŠŤÚÝŽÖÜ]", part):
                    continue
                ps = s + pm.start() + (len(pm.group(0)) - len(pm.group(0).lstrip()))
                out.append(Mention(ps, ps + len(part), Cat.PERSON, "ner", conf,
                                   reason="Rozpoznané modelom" if conf == "check" else "", extra={"score": score}))
        elif typ == "LOC":
            # a location only matters when it is street-level (has a house number)
            tail = text[e:e + 12]
            m2 = re.match(r"\s?\d{1,5}(?:/\d{1,5})?[a-zA-Z]?\b", tail)
            if m2:
                out.append(Mention(s, e + m2.end(), Cat.ADDRESS, "ner", "high" if score > 0.8 else "check",
                                   reason="Rozpoznané modelom", extra={"score": score}))
    return out
