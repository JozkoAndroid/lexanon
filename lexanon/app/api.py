"""Everything the window can ask for. No GUI code here: the same object serves pywebview (the real app)
and a small HTTP harness used for automated UI tests."""
from __future__ import annotations

import base64
import logging
import os
import subprocess
import sys
import threading
import time
import traceback
from pathlib import Path

from .. import __version__
from ..engine import Case, Settings
from ..formats.common import UserError
from ..formats.docx import DocxDoc
from ..formats.image import ImageDoc
from ..model import CATEGORY_INFO, Cat
from ..service import SUPPORTED, open_document, save_document
from . import keystore

log = logging.getLogger("lexanon")

# UI groups (design C): one colour per kind of datum
GROUPS = [
    ("person", "Osoby", [Cat.PERSON]),
    ("addr", "Adresy", [Cat.ADDRESS]),
    ("num", "Dátumy narodenia a čísla", [Cat.BIRTHDATE, Cat.BIRTH_NUMBER, Cat.ID_DOC, Cat.ACCOUNT, Cat.VEHICLE,
                                          Cat.COMPANY_ID, Cat.CASE_NO]),
    ("contact", "Kontakty", [Cat.PHONE, Cat.EMAIL]),
]
GROUP_OF = {c: g for g, _, cats in GROUPS for c in cats}
KIND_NAME = {"pdf": "PDF", "docx": "Word", "image": "Obrázok"}
MAX_FILE_MB = 300


def _documents_dir() -> Path:
    home = Path.home()
    for cand in (home / "Documents", home / "Dokumenty"):
        if cand.is_dir():
            return cand
    return home


class Job:
    def __init__(self) -> None:
        self.state = "idle"        # idle | running | done | error
        self.msg = ""
        self.frac = 0.0
        self.error = ""
        self.result = None

    def as_dict(self) -> dict:
        d = {"state": self.state, "msg": self.msg, "frac": round(self.frac, 3), "error": self.error}
        if self.state == "done" and isinstance(self.result, dict):
            d["result"] = self.result
        return d


class Api:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._window = None                       # set by main.py (pywebview)
        self._keys = keystore.KeyStore()
        self._settings = Settings.from_dict(keystore.load_settings().get("engine", {}))
        self._prefs = keystore.load_settings().get("prefs", {"out_mode": "beside", "out_dir": ""})
        self._job = Job()
        self._case: Case | None = None
        self._items: list[dict] = []              # files of the current case: {name, path, data?, error?, doc_index?}
        self._saved: list[dict] = []
        self._key_id: str | None = None
        threading.Thread(target=self._warm_up, daemon=True).start()

    # ------------------------------------------------------------------ helpers

    def _warm_up(self) -> None:
        try:
            from ..detect import ner
            ner.get_model()
        except Exception:
            log.exception("model warm-up failed")

    def _run(self, fn) -> dict:
        with self._lock:
            if self._job.state == "running":
                return {"ok": False, "error": "Práve prebieha iná operácia."}
            self._job = Job()
            self._job.state = "running"
        job = self._job

        def target():
            try:
                job.result = fn(job)
                job.state = "done"
            except UserError as ex:
                job.error, job.state = str(ex), "error"
            except Exception as ex:   # never let the window hang on an unexpected error
                log.exception("job failed")
                job.error = f"Neočakávaná chyba: {ex.__class__.__name__}. Skúste to znova; ak sa opakuje, pošlite súbor lexanon.log."
                job.state = "error"
                _write_log(traceback.format_exc())

        threading.Thread(target=target, daemon=True).start()
        return {"ok": True}

    def _persist(self) -> None:
        keystore.save_settings({"engine": self._settings.to_dict(), "prefs": self._prefs})

    # ------------------------------------------------------------------ basics

    def info(self) -> dict:
        return {"version": __version__, "settings": self._settings.to_dict(), "prefs": self._prefs,
                "can_persist_keys": keystore.CAN_PERSIST, "has_case": self._case is not None,
                "formats": sorted(SUPPORTED), "groups": [{"key": k, "name": n} for k, n, _ in GROUPS],
                "categories": [{"key": c.value, "name": CATEGORY_INFO[c][0], "group": GROUP_OF[c]} for c in Cat]}

    def status(self) -> dict:
        return self._job.as_dict()

    def pick_files(self) -> list[str]:
        if not self._window:
            return []
        import webview
        types = ("Dokumenty (*.pdf;*.docx;*.jpg;*.jpeg;*.png;*.heic;*.heif;*.tif;*.tiff;*.webp;*.bmp;*.gif)",
                 "Všetky súbory (*.*)")
        res = self._window.create_file_dialog(webview.FileDialog.OPEN, allow_multiple=True, file_types=types)
        return list(res or [])

    def pick_folder(self) -> str:
        if not self._window:
            return ""
        import webview
        res = self._window.create_file_dialog(webview.FileDialog.FOLDER)
        return res[0] if res else ""

    def describe_paths(self, paths: list[str]) -> list[dict]:
        """Name, size and whether Lexanon can read each chosen file (before processing starts)."""
        out = []
        for p in paths:
            pp = Path(p)
            d = {"path": str(pp), "name": pp.name, "size": pp.stat().st_size if pp.exists() else 0, "error": ""}
            ext = pp.suffix.lower()
            if not pp.exists():
                d["error"] = "Súbor sa nenašiel."
            elif ext == ".doc":
                d["error"] = "Starý formát .doc: otvorte ho vo Worde a uložte ako .docx."
            elif ext not in SUPPORTED:
                d["error"] = "Tento formát Lexanon nespracuje."
            elif d["size"] > MAX_FILE_MB * 1_000_000:
                d["error"] = f"Súbor je väčší ako {MAX_FILE_MB} MB."
            out.append(d)
        return out

    # ------------------------------------------------------------------ processing

    def start(self, files: list[dict], names: str = "") -> dict:
        """files: [{path}] or [{name, data (base64)}] for files dropped without a path."""
        files = [f for f in files if f.get("path") or f.get("data")]
        if not files:
            return {"ok": False, "error": "Nevybrali ste žiadny súbor."}
        user_names = [n.strip() for n in names.replace(";", ",").replace("\n", ",").split(",") if n.strip()]

        def work(job: Job):
            case = Case(Settings.from_dict(self._settings.to_dict()))
            case.user_names = user_names
            items = []
            n = len(files)
            for i, f in enumerate(files):
                name = f.get("name") or Path(f["path"]).name
                item = {"name": name, "path": f.get("path", ""), "error": "", "doc_index": None}
                job.msg, job.frac = f"Otváram {name}", i / n * 0.8
                try:
                    data = base64.b64decode(f["data"]) if f.get("data") else Path(f["path"]).read_bytes()

                    def prog(msg, frac, i=i):
                        job.msg, job.frac = msg, (i + max(0.0, min(1.0, frac))) / n * 0.8

                    doc = open_document(name, data, prog)
                    case.docs.append(doc)
                    item["doc_index"] = len(case.docs) - 1
                except UserError as ex:
                    item["error"] = str(ex)
                except OSError:
                    item["error"] = "Súbor sa nedá prečítať. Nie je otvorený v inom programe?"
                except Exception as ex:
                    log.exception("open failed")
                    _write_log(traceback.format_exc())
                    item["error"] = f"Súbor sa nepodarilo otvoriť ({ex.__class__.__name__})."
                items.append(item)
            if not case.docs:
                raise UserError(items[0]["error"] if len(items) == 1 else "Žiadny zo súborov sa nepodarilo otvoriť.")
            job.msg, job.frac = "Hľadám osobné údaje", 0.82
            case.analyze(lambda m, fr: setattr(job, "msg", m))
            with self._lock:
                self._case, self._items, self._saved, self._key_id = case, items, [], None
            job.msg, job.frac = "Hotovo", 1.0
            return True

        return self._run(work)

    # ------------------------------------------------------------------ review data

    def _value_dict(self, v, idx: dict) -> dict:
        info = CATEGORY_INFO[v.cat]
        texts, docs = idx.get(v.id, (set(), set()))
        return {"id": v.id, "cat": v.cat.value, "catName": info[0], "group": GROUP_OF[v.cat], "display": v.display,
                "label": v.label, "count": v.count, "enabled": v.enabled, "check": v.confidence == "check",
                "reason": v.reason, "kept": v.kept_by_setting, "manual": bool(v.sources & {"manual", "user"}),
                "forms": sorted(texts - {v.display})[:4], "docs": sorted(docs)}

    def review(self) -> dict:
        case = self._case
        if not case:
            return {"files": [], "groups": [], "checks": []}
        vals = [v for v in case.values.values() if v.count or v.sources & {"manual", "user"}]
        vals.sort(key=lambda v: v.order_key)
        idx: dict[int, tuple[set, set]] = {}      # value id -> (surface forms, doc indices), built once
        for di, occs in case.occ.items():
            for o in occs:
                t, d = idx.setdefault(o.value_id, (set(), set()))
                t.add(o.text)
                d.add(di)
        groups = []
        for key, name, cats in GROUPS:
            items = [self._value_dict(v, idx) for v in vals if v.cat in cats]
            if items:
                groups.append({"key": key, "name": name, "items": items})
        checks = [self._value_dict(v, idx) for v in vals if v.confidence == "check" and v.count]
        files = []
        for i, it in enumerate(self._items):
            f = {"index": i, "name": it["name"], "error": it["error"], "kind": None, "pages": 0, "warnings": [],
                 "outName": "", "count": 0}
            if it["doc_index"] is not None:
                doc = case.docs[it["doc_index"]]
                f["kind"] = doc.kind
                f["kindName"] = KIND_NAME.get(doc.kind, doc.kind)
                f["pages"] = getattr(doc, "page_count", 1) if doc.kind != "docx" else 1
                f["warnings"] = list(doc.warnings)
                f["outName"] = case.anonymize_filename(doc.name) + doc.output_ext()
                f["count"] = len({o.value_id for o in case.active_occurrences(it["doc_index"])})
                f["doc"] = it["doc_index"]
            files.append(f)
        active = sum(1 for v in vals if v.enabled and v.count)
        return {"files": files, "groups": groups, "checks": checks, "total": active,
                "pending": len(checks), "values": len(vals)}

    def _boxes(self, doc, di: int, unit_filter=None) -> list[dict]:
        case = self._case
        occs = [o for o in case.occ.get(di, []) if unit_filter is None or o.unit == unit_filter]
        if isinstance(doc, DocxDoc):
            raw = doc.image_boxes(occs)
        else:
            raw = doc.boxes(occs)
        out = []
        for b in raw:
            v = case.values[b["value_id"]]
            out.append({"page": b["page"], "x": b["x"], "y": b["y"], "w": b["w"], "h": b["h"], "vid": v.id,
                        "label": v.label, "group": GROUP_OF[v.cat], "enabled": v.enabled,
                        "check": v.confidence == "check", "first": b.get("first", True)})
        return out

    def page(self, doc_index: int, pno: int) -> dict:
        """Picture of one page (PDF) or of the photo, as a data URL. Boxes come from doc_boxes."""
        doc = self._case.docs[doc_index]
        if isinstance(doc, DocxDoc):
            return {"error": "Word nemá strany ako obrázky."}
        im = doc.page_image(pno, 2.0) if doc.kind == "pdf" else doc.page_image(0, 1800)
        src = f"data:image/png;base64,{im['png']}" if "png" in im else f"data:image/jpeg;base64,{im['jpg']}"
        return {"src": src, "w": im["w"], "h": im["h"]}

    def doc_boxes(self, doc_index: int) -> list[dict]:
        """Boxes of everything found in a PDF or photo, all pages, in page units (points or pixels)."""
        doc = self._case.docs[doc_index]
        if isinstance(doc, DocxDoc):
            return []
        return self._boxes(doc, doc_index)

    def page_sizes(self, doc_index: int) -> list[dict]:
        doc = self._case.docs[doc_index]
        if doc.kind == "pdf":
            import pymupdf as fitz
            d = fitz.open(stream=doc.work, filetype="pdf")
            return [{"w": p.rect.width, "h": p.rect.height} for p in d]
        if doc.kind == "image":
            return [{"w": doc.img.width, "h": doc.img.height}]
        return []

    def blocks(self, doc_index: int) -> list[dict]:
        """A Word file as a list of paragraphs, each split into plain text and found values."""
        case = self._case
        doc = case.docs[doc_index]
        by_unit: dict[int, list] = {}
        for o in case.occ.get(doc_index, []):
            by_unit.setdefault(o.unit, []).append(o)
        out = []
        boxes = self._boxes(doc, doc_index)
        for b in doc.preview_blocks():
            u = b["unit"]
            if b["type"] == "img":
                out.append({"type": "img", "title": b["title"], "src": f"data:image/jpeg;base64,{b['jpg']}",
                            "w": b["w"], "h": b["h"], "boxes": [x for x in boxes if x["page"] == u]})
                continue
            text = doc.units[u]
            if not text.strip():
                continue
            segs, pos = [], 0
            for o in sorted(by_unit.get(u, []), key=lambda o: o.start):
                if o.start < pos:
                    continue
                if o.start > pos:
                    segs.append({"t": text[pos:o.start]})
                v = case.values[o.value_id]
                segs.append({"t": text[o.start:o.end], "vid": v.id, "label": v.label, "group": GROUP_OF[v.cat],
                             "enabled": v.enabled, "check": v.confidence == "check"})
                pos = o.end
            if pos < len(text):
                segs.append({"t": text[pos:]})
            out.append({"type": b["type"], "title": b["title"], "segs": segs})
        return out

    # ------------------------------------------------------------------ edits

    def set_value(self, vid: int, enabled: bool) -> dict:
        with self._lock:
            if self._case and vid in self._case.values:
                self._case.set_enabled(vid, bool(enabled))
                self._case.find_occurrences()
        return self.review()

    def add_value(self, text: str, cat: str) -> dict:
        text = " ".join((text or "").split())
        if len(text) < 2:
            return {"ok": False, "error": "Napíšte aspoň dva znaky."}
        try:
            c = Cat(cat)
        except ValueError:
            return {"ok": False, "error": "Neznámy druh údaja."}

        def work(job: Job):
            job.msg = f"Hľadám „{text}“ vo všetkých súboroch"
            self._case.add_manual(text, c)
            self._case.analyze()
            found = [v for v in self._case.values.values() if "manual" in v.sources]
            return {"found": sum(v.count for v in found)}

        return self._run(work)

    # ------------------------------------------------------------------ saving

    def _out_dir(self, item: dict) -> Path:
        if self._prefs.get("out_mode") == "folder" and self._prefs.get("out_dir"):
            return Path(self._prefs["out_dir"])
        if item.get("path"):
            parent = Path(item["path"]).parent
            if os.access(parent, os.W_OK):
                return parent
        return _documents_dir() / "Lexanon"

    def save(self) -> dict:
        def work(job: Job):
            case = self._case
            todo = [it for it in self._items if it["doc_index"] is not None]
            results = []
            for k, it in enumerate(todo):
                di = it["doc_index"]
                job.msg, job.frac = f"Ukladám a overujem {it['name']}", k / len(todo)
                try:
                    res = save_document(case, di, self._out_dir(it))
                    results.append({"name": it["name"], "ok": res.ok, "path": res.out_path, "outName": res.name,
                                    "checked": res.checked_values, "message": res.message,
                                    "leaks": [{"label": l["label"], "found": l["found"]} for l in res.leaks[:5]]})
                except Exception as ex:
                    log.exception("save failed")
                    _write_log(traceback.format_exc())
                    results.append({"name": it["name"], "ok": False, "path": "", "outName": "", "checked": 0,
                                    "message": f"Súbor sa nepodarilo uložiť ({ex.__class__.__name__}).", "leaks": []})
            ok_files = [r["outName"] for r in results if r["ok"]]
            if ok_files:
                self._key_id = self._keys.save(ok_files, case.mapping(), self._key_id)
            self._saved = results
            job.frac = 1.0
            return results

        return self._run(work)

    def saved_results(self) -> dict:
        return {"results": self._saved, "key_id": self._key_id, "can_persist": keystore.CAN_PERSIST}

    def _is_ours(self, path: str) -> bool:
        """Only files Lexanon saved in this session may be opened from the window."""
        return bool(path) and any(r.get("path") == path for r in self._saved)

    def open_path(self, path: str) -> dict:
        if not self._is_ours(path):
            return {"ok": False, "error": "Tento súbor Lexanon neotvorí."}
        p = Path(path)
        if not p.exists():
            return {"ok": False, "error": "Súbor alebo priečinok už neexistuje."}
        try:
            if sys.platform == "win32":
                os.startfile(str(p))  # type: ignore[attr-defined]
            elif sys.platform == "darwin":
                subprocess.Popen(["open", str(p)])
            else:
                subprocess.Popen(["xdg-open", str(p)])
            return {"ok": True}
        except OSError:
            log.exception("open failed")
            return {"ok": False, "error": "Súbor sa nepodarilo otvoriť. Nájdete ho v priečinku uvedenom vyššie."}

    def show_in_folder(self, path: str) -> dict:
        if not self._is_ours(path):
            return {"ok": False, "error": "Tento súbor Lexanon neotvorí."}
        p = Path(path)
        if not p.exists():
            return {"ok": False, "error": "Súbor už neexistuje."}
        try:
            if sys.platform == "win32":
                subprocess.Popen(["explorer", "/select,", str(p)])
            else:
                subprocess.Popen(["xdg-open", str(p.parent)])
            return {"ok": True}
        except OSError:
            log.exception("open failed")
            return {"ok": False, "error": "Súbor sa nepodarilo otvoriť. Nájdete ho v priečinku uvedenom vyššie."}

    def new_case(self) -> dict:
        with self._lock:
            self._case, self._items, self._saved, self._key_id = None, [], [], None
            self._job = Job()
        return {"ok": True}

    # ------------------------------------------------------------------ restore

    def restore_keys(self) -> list[dict]:
        out = []
        for r in self._keys.list():
            out.append({"id": r["id"], "files": r["files"], "count": r["count"],
                        "when": time.strftime("%d. %m. %Y %H:%M", time.localtime(r["time"])),
                        "current": r["id"] == self._key_id})
        return out

    def restore(self, text: str, key_id: str) -> dict:
        rec = self._keys.get(key_id)
        if not rec:
            return {"ok": False, "error": "Kľúč k tejto veci sa nenašiel."}
        out, n = keystore.restore_text(text or "", rec["mapping"])
        return {"ok": True, "text": out, "replaced": n}

    def clear_keys(self) -> dict:
        self._keys.clear()
        self._key_id = None
        return {"ok": True}

    # ------------------------------------------------------------------ settings

    def set_settings(self, engine: dict, prefs: dict) -> dict:
        self._settings = Settings.from_dict(engine or {})
        mode = (prefs or {}).get("out_mode", "beside")
        self._prefs = {"out_mode": mode if mode in ("beside", "folder") else "beside",
                      "out_dir": (prefs or {}).get("out_dir", "")}
        self._persist()
        if self._case:   # apply to the open case right away
            self._case.settings = Settings.from_dict(self._settings.to_dict())
            self._case.analyze()
        return self.info()


def _write_log(text: str) -> None:
    try:
        with open(keystore.data_dir() / "lexanon.log", "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + text + "\n")
    except OSError:
        pass
