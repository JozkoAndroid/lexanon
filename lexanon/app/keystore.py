"""Local storage: settings (plain JSON) and the restore keys of past cases.

A restore key maps labels back to real names ("OSOBA 1" -> "Ján Novák"), so it is personal data. On Windows it
is encrypted with DPAPI: only the same Windows user on the same PC can read it. Elsewhere (development only)
keys stay in memory and are never written to disk.
"""
from __future__ import annotations

import json
import re
import os
import sys
import time
import uuid
from pathlib import Path

KEEP_DAYS = 90


def data_dir() -> Path:
    base = os.environ.get("APPDATA") if sys.platform == "win32" else None
    d = Path(base) / "Lexanon" if base else Path.home() / ".lexanon"
    d.mkdir(parents=True, exist_ok=True)
    return d


# ---------------------------------------------------------------- DPAPI

if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    class _Blob(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    _crypt32 = ctypes.windll.crypt32
    _kernel32 = ctypes.windll.kernel32
    _ENTROPY = b"Lexanon restore key v1"

    def _call(fn, data: bytes, protect: bool) -> bytes:
        # the buffers must stay referenced until the call returns
        src = ctypes.create_string_buffer(data, len(data))
        ent = ctypes.create_string_buffer(_ENTROPY, len(_ENTROPY))
        b_in = _Blob(len(data), ctypes.cast(src, ctypes.POINTER(ctypes.c_char)))
        b_ent = _Blob(len(_ENTROPY), ctypes.cast(ent, ctypes.POINTER(ctypes.c_char)))
        out = _Blob()
        desc = "Lexanon" if protect else None
        if not fn(ctypes.byref(b_in), desc, ctypes.byref(b_ent), None, None, 0x01, ctypes.byref(out)):  # UI_FORBIDDEN
            raise OSError("DPAPI call failed")
        try:
            return ctypes.string_at(out.pbData, out.cbData)
        finally:
            _kernel32.LocalFree(out.pbData)

    def _protect(data: bytes) -> bytes:
        return _call(_crypt32.CryptProtectData, data, True)

    def _unprotect(data: bytes) -> bytes:
        return _call(_crypt32.CryptUnprotectData, data, False)

    CAN_PERSIST = True
else:
    CAN_PERSIST = False


# ---------------------------------------------------------------- settings

def load_settings() -> dict:
    p = data_dir() / "settings.json"
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return {}


def save_settings(d: dict) -> None:
    p = data_dir() / "settings.json"
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(p)


# ---------------------------------------------------------------- restore keys

class KeyStore:
    def __init__(self) -> None:
        self._mem: dict[str, dict] = {}
        self.dir = data_dir() / "keys"
        if CAN_PERSIST:
            self.dir.mkdir(exist_ok=True)
            self._purge_old()

    def _purge_old(self) -> None:
        limit = time.time() - KEEP_DAYS * 86400
        for f in self.dir.glob("*.lxk"):
            try:
                if f.stat().st_mtime < limit:
                    f.unlink()
            except OSError:
                pass

    def save(self, files: list[str], mapping: dict[str, str], key_id: str | None = None) -> str:
        key_id = key_id or time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6]
        rec = {"id": key_id, "time": time.time(), "files": files, "mapping": mapping}
        self._mem[key_id] = rec
        if CAN_PERSIST:
            (self.dir / f"{key_id}.lxk").write_bytes(_protect(json.dumps(rec, ensure_ascii=False).encode("utf-8")))
        return key_id

    def get(self, key_id: str) -> dict | None:
        if not re.fullmatch(r"[\w-]{1,64}", key_id or ""):    # ids are made here; never a path
            return None
        if key_id in self._mem:
            return self._mem[key_id]
        if CAN_PERSIST:
            f = self.dir / f"{key_id}.lxk"
            if f.exists():
                try:
                    return json.loads(_unprotect(f.read_bytes()).decode("utf-8"))
                except Exception:
                    return None
        return None

    def list(self) -> list[dict]:
        recs = dict(self._mem)
        if CAN_PERSIST:
            for f in self.dir.glob("*.lxk"):
                if f.stem not in recs:
                    r = self.get(f.stem)
                    if r:
                        recs[f.stem] = r
        out = [{"id": r["id"], "time": r["time"], "files": r["files"], "count": len(r["mapping"])}
               for r in recs.values()]
        return sorted(out, key=lambda r: -r["time"])

    def clear(self) -> None:
        self._mem.clear()
        if CAN_PERSIST:
            for f in self.dir.glob("*.lxk"):
                try:
                    f.unlink()
                except OSError:
                    pass


def restore_text(text: str, mapping: dict[str, str]) -> tuple[str, int]:
    """Put real values back into an AI answer: "[OSOBA 1]", "OSOBA 1", "Osoba 1", also declined
    forms the AI may write ("OSOBE 1", "ADRESOU 2") -> the real value."""
    import re
    if not mapping:
        return text, 0

    def label_rx(label: str) -> str:
        words = label.split()
        first = re.escape(words[0])
        if words[0].upper().endswith("A") and len(words[0]) > 3:
            first = re.escape(words[0][:-1]) + "(?:A|E|U|OU|Y|ÁM|ÁCH|AMI)"
        return r"\s+".join([first] + [re.escape(w) for w in words[1:]])

    labels = sorted(mapping, key=len, reverse=True)
    pats = [(label_rx(l), l) for l in labels]
    rx = re.compile(r"\[?(?<![\w])(?:" + "|".join(f"(?P<g{i}>{p})" for i, (p, _) in enumerate(pats)) + r")(?![\w/])\]?",
                    re.IGNORECASE)
    n = 0

    def rep(m: re.Match) -> str:
        nonlocal n
        for i, (_, label) in enumerate(pats):
            if m.group(f"g{i}") is not None:
                n += 1
                return mapping[label]
        return m.group(0)

    return rx.sub(rep, text), n
