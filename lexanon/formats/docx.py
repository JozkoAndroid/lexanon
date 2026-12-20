"""Word (.docx): text replaced inside the XML, tracked changes accepted, comments and metadata removed,
pictures inside the document OCRed and redacted."""
from __future__ import annotations

import base64
import io
import re
import zipfile
from dataclasses import dataclass, field
from urllib.parse import unquote

from lxml import etree

from ..model import Occurrence
from .common import BaseDoc, UserError
from .image import ImageDoc

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PKG_REL = "http://schemas.openxmlformats.org/package/2006/relationships"
CT_NS = "http://schemas.openxmlformats.org/package/2006/content-types"
XML_SPACE = "{http://www.w3.org/XML/1998/namespace}space"


def w(tag: str) -> str:
    return f"{{{W}}}{tag}"


TEXT_PART_RE = re.compile(r"^word/(document|header\d*|footer\d*|footnotes|endnotes|glossary/document)\.xml$")
COMMENT_PART_RE = re.compile(r"^word/(comments\w*|people)\.xml$")
IMAGE_RE = re.compile(r"\.(png|jpe?g|gif|bmp|tiff?|webp)$", re.I)
UNREADABLE_IMG_RE = re.compile(r"\.(emf|wmf|svg)$", re.I)
PART_TITLE = {"document": "Text", "footnotes": "Poznámky pod čiarou", "endnotes": "Vysvetlivky",
              "glossary/document": "Stavebné bloky"}

REMOVE_TAGS = {w(t) for t in ("del", "moveFrom", "moveFromRangeStart", "moveFromRangeEnd", "moveToRangeStart",
                              "moveToRangeEnd", "rPrChange", "pPrChange", "sectPrChange", "tblPrChange", "trPrChange",
                              "tcPrChange", "tblGridChange", "numberingChange", "commentRangeStart", "commentRangeEnd",
                              "cellDel", "cellIns", "cellMerge", "customXmlDelRangeStart", "customXmlDelRangeEnd",
                              "customXmlMoveFromRangeStart", "customXmlMoveFromRangeEnd", "proofErr")}
UNWRAP_TAGS = {w("ins"), w("moveTo")}
SAFE_ATTRS = {"descr", "title", "tooltip", "alias", "tag", "displayText", "value", "lastValue", "name", "author",
              "initials"}


@dataclass
class TUnit:
    part: str
    kind: str                     # "p", "instr", "meta", "image"
    nodes: list = field(default_factory=list)   # per char: (element, offset) or None
    text: str = ""
    title: str = ""
    media: str = ""               # for image units


def _parser():
    return etree.XMLParser(resolve_entities=False, huge_tree=True, remove_blank_text=False)


def _walk_runs(p):
    """Yield text-bearing elements of paragraph p in order, not descending into nested paragraphs."""
    stack = list(reversed(list(p)))
    while stack:
        el = stack.pop()
        if not isinstance(el.tag, str):
            continue
        if el.tag == w("p"):
            continue
        if el.tag in (w("t"), w("tab"), w("br"), w("cr"), w("noBreakHyphen"), w("instrText"), w("ptab")):
            yield el
            continue
        stack.extend(reversed(list(el)))


class Package:
    """Parsed .docx with text units mapped back to XML nodes."""

    def __init__(self, data: bytes):
        try:
            self.zin = zipfile.ZipFile(io.BytesIO(data))
        except zipfile.BadZipFile as ex:
            raise UserError("Dokument sa nedá otvoriť. Je chránený heslom alebo nie je vo formáte Word (.docx).") from ex
        names = self.zin.namelist()
        if "word/document.xml" not in names:
            raise UserError("Toto nie je dokument Word (.docx).")
        self.names = names
        self.trees: dict[str, etree._ElementTree] = {}
        self.removed: set[str] = set()
        self.warnings: list[str] = []
        for n in names:
            if n.endswith(".xml") or n.endswith(".rels"):
                try:
                    self.trees[n] = etree.parse(io.BytesIO(self.zin.read(n)), _parser())
                except etree.XMLSyntaxError:
                    pass
        self._accept_revisions_and_drop_comments()
        self._drop_embeddings()
        self.units: list[TUnit] = []
        self._build_units()

    # ---------------------------------------------------------------- cleaning

    def _rels_of(self, part: str) -> str:
        d, f = part.rsplit("/", 1) if "/" in part else ("", part)
        return f"{d}/_rels/{f}.rels" if d else f"_rels/{f}.rels"

    def _remove_part(self, part: str) -> None:
        self.removed.add(part)
        self.removed.add(self._rels_of(part))
        ct = self.trees.get("[Content_Types].xml")
        if ct is not None:
            for ov in ct.getroot().findall(f"{{{CT_NS}}}Override"):
                if ov.get("PartName", "").lstrip("/") == part:
                    ov.getparent().remove(ov)
        for rn, tree in self.trees.items():
            if not rn.endswith(".rels"):
                continue
            base = rn.replace("_rels/", "").rsplit(".rels", 1)[0]
            base_dir = base.rsplit("/", 1)[0] if "/" in base else ""
            for rel in tree.getroot().findall(f"{{{PKG_REL}}}Relationship"):
                if rel.get("TargetMode") == "External":
                    continue
                tgt = rel.get("Target", "")
                full = tgt.lstrip("/") if tgt.startswith("/") else _norm(f"{base_dir}/{tgt}" if base_dir else tgt)
                if full == part:
                    rel.getparent().remove(rel)

    def _accept_revisions_and_drop_comments(self) -> None:
        tracked = False
        for name, tree in self.trees.items():
            if not name.startswith("word/") or name.endswith(".rels"):
                continue
            root = tree.getroot()
            for el in list(root.iter(*REMOVE_TAGS)):
                if el.tag in (w("del"), w("moveFrom")):
                    tracked = True
                par = el.getparent()
                if par is not None:
                    par.remove(el)
            for el in list(root.iter(*UNWRAP_TAGS)):
                tracked = True
                par = el.getparent()
                if par is None:
                    continue
                idx = par.index(el)
                for ch in list(el):
                    par.insert(idx, ch)
                    idx += 1
                par.remove(el)
            for ref in list(root.iter(w("commentReference"))):
                run = ref.getparent()
                run.remove(ref)
                if run.tag == w("r") and not [c for c in run if c.tag != w("rPr")]:
                    run.getparent().remove(run)
            for el in list(root.iter(w("docVars"), w("attachedTemplate"), w("trackRevisions"))):
                el.getparent().remove(el)
        if tracked:
            self.warnings.append("Sledované zmeny boli prijaté, vymazaný text bol z dokumentu odstránený.")
        comment_parts = [n for n in self.names if COMMENT_PART_RE.match(n)]
        if any("comments" in n for n in comment_parts):
            self.warnings.append("Komentáre boli z dokumentu odstránené.")
        for n in comment_parts:
            self._remove_part(n)
        for n in self.names:
            if n == "docProps/custom.xml":
                self._remove_part(n)
        # attached template path (C:\Users\...) lives in settings.xml.rels
        rels = self.trees.get("word/_rels/settings.xml.rels")
        if rels is not None:
            for rel in rels.getroot().findall(f"{{{PKG_REL}}}Relationship"):
                if rel.get("Type", "").endswith("/attachedTemplate"):
                    rel.getparent().remove(rel)

    def _drop_embeddings(self) -> None:
        emb = [n for n in self.names if n.startswith("word/embeddings/") or re.match(r"word/afchunk", n)]
        if not emb:
            return
        for name, tree in self.trees.items():
            if TEXT_PART_RE.match(name):
                root = tree.getroot()
                for el in list(root.iter(w("object"), w("altChunk"))):
                    par = el.getparent()
                    par.remove(el)
        for n in emb:
            self._remove_part(n)
        self.warnings.append("Dokument obsahoval vložené objekty (napr. Excel alebo iný dokument). Lexanon ich nevie "
                             "skontrolovať, preto boli odstránené.")

    # ---------------------------------------------------------------- units

    def _part_title(self, part: str) -> str:
        m = TEXT_PART_RE.match(part)
        key = m.group(1) if m else part
        if key.startswith("header"):
            return "Hlavička"
        if key.startswith("footer"):
            return "Päta"
        return PART_TITLE.get(key, "Text")

    def _build_units(self) -> None:
        order = sorted((n for n in self.trees if TEXT_PART_RE.match(n)),
                       key=lambda n: (0 if "header" in n else 1 if n == "word/document.xml" else 2, n))
        for part in order:
            root = self.trees[part].getroot()
            title = self._part_title(part)
            for p in root.iter(w("p")):
                u = TUnit(part, "p", title=title)
                iu = TUnit(part, "instr", title=title)
                chars: list[str] = []
                ichars: list[str] = []
                for el in _walk_runs(p):
                    if el.tag == w("t"):
                        t = el.text or ""
                        for k, c in enumerate(t):
                            chars.append(c)
                            u.nodes.append((el, k))
                    elif el.tag == w("instrText"):
                        t = el.text or ""
                        for k, c in enumerate(t):
                            ichars.append(c)
                            iu.nodes.append((el, k))
                    elif el.tag in (w("tab"), w("ptab")):
                        chars.append("\t")
                        u.nodes.append(None)
                    elif el.tag in (w("br"), w("cr")):
                        chars.append("\n")
                        u.nodes.append(None)
                    elif el.tag == w("noBreakHyphen"):
                        chars.append("-")
                        u.nodes.append(None)
                u.text = "".join(chars)
                iu.text = "".join(ichars)
                if u.text.strip():
                    self.units.append(u)
                if iu.text.strip():
                    self.units.append(iu)
        # metadata and alt texts: detection only (replaced by the generic pass)
        meta = []
        for name in ("docProps/core.xml", "docProps/app.xml"):
            t = self.trees.get(name)
            if t is not None:
                meta += [x for x in t.getroot().itertext() if x and x.strip()]
        for name, t in self.trees.items():
            if name.endswith(".rels") or name.startswith("docProps/"):
                continue
            for el in t.getroot().iter():
                if not isinstance(el.tag, str):
                    continue
                for a, v in el.attrib.items():
                    if a.split("}")[-1] in ("descr", "title", "tooltip") and v.strip():
                        meta.append(v)
            if not TEXT_PART_RE.match(name):
                meta += [x for x in t.getroot().itertext() if x and x.strip() and len(x.strip()) > 2]
        if meta:
            self.units.append(TUnit("meta", "meta", text="\n".join(meta), title="Vlastnosti dokumentu"))

    # ---------------------------------------------------------------- writing

    def replace_in_unit(self, u: TUnit, occs: list[tuple[int, int, str]]) -> None:
        """Replace [start, end) of the unit text with label, across runs."""
        for s, e, lab in sorted(occs, key=lambda x: -x[0]):
            # collect affected (node, offset) pairs
            per_node: dict = {}
            order = []
            for i in range(s, min(e, len(u.nodes))):
                ref = u.nodes[i]
                if ref is None:
                    continue
                el, k = ref
                if el not in per_node:
                    per_node[el] = [k, k]
                    order.append(el)
                else:
                    per_node[el][0] = min(per_node[el][0], k)
                    per_node[el][1] = max(per_node[el][1], k)
            for n, el in enumerate(order):
                a, b = per_node[el]
                t = el.text or ""
                el.text = t[:a] + (lab if n == 0 else "") + t[b + 1:]
                el.set(XML_SPACE, "preserve")

    def serialize(self, images: dict[str, bytes]) -> bytes:
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
            for info in self.zin.infolist():
                n = info.filename
                if n in self.removed:
                    continue
                if n in images:
                    data = images[n]
                elif n in self.trees:
                    data = etree.tostring(self.trees[n], xml_declaration=True, encoding="UTF-8", standalone=True)
                else:
                    data = self.zin.read(n)
                zi = zipfile.ZipInfo(n, date_time=(1980, 1, 1, 0, 0, 0))
                zi.compress_type = zipfile.ZIP_DEFLATED
                z.writestr(zi, data)
        return out.getvalue()


def _norm(path: str) -> str:
    parts = []
    for p in path.split("/"):
        if p == "..":
            if parts:
                parts.pop()
        elif p and p != ".":
            parts.append(p)
    return "/".join(parts)


class DocxDoc(BaseDoc):
    kind = "docx"

    def __init__(self, name: str, data: bytes, progress=None):
        self.name = name
        self.data = data
        pkg = Package(data)
        self.warnings = list(pkg.warnings)
        self.tunits = pkg.units
        self.units = [u.text for u in pkg.units]
        self.images: dict[str, ImageDoc] = {}
        media = [n for n in pkg.names if n.startswith("word/media/") and n not in pkg.removed]
        if any(UNREADABLE_IMG_RE.search(n) for n in media):
            self.warnings.append("Dokument obsahuje vektorové obrázky (EMF/WMF), ktorých text sa nedá skontrolovať.")
        for i, n in enumerate(m for m in media if IMAGE_RE.search(m)):
            raw = pkg.zin.read(n)
            if len(raw) < 3000:
                continue
            if progress:
                progress(f"Rozpoznávam text na obrázku v dokumente {name}", 0.5)
            try:
                idoc = ImageDoc(n.rsplit("/", 1)[-1], raw)
            except UserError:
                continue
            if min(idoc.img.size) < 64:
                continue
            self.images[n] = idoc
            self.tunits.append(TUnit(n, "image", text=idoc.units[0], title="Obrázok v dokumente", media=n))
            self.units.append(idoc.units[0])
        self.page_count = 1

    # ---------------------------------------------------------------- preview

    def preview_blocks(self) -> list[dict]:
        blocks = []
        for i, u in enumerate(self.tunits):
            if u.kind == "p":
                blocks.append({"type": "p", "unit": i, "title": u.title})
            elif u.kind == "image":
                im = self.images[u.media].page_image(0, 900)
                blocks.append({"type": "img", "unit": i, "title": u.title, **im})
            elif u.kind in ("instr", "meta"):
                blocks.append({"type": "meta", "unit": i, "title": "Skryté údaje dokumentu" if u.kind == "instr" else u.title})
        return blocks

    def image_boxes(self, occs: list[Occurrence]) -> list[dict]:
        out = []
        for o in occs:
            u = self.tunits[o.unit]
            if u.kind != "image":
                continue
            idoc = self.images[u.media]
            for b in idoc.boxes([Occurrence(0, o.start, o.end, o.value_id, o.text)]):
                b["page"] = o.unit
                out.append(b)
        return out

    # ---------------------------------------------------------------- write

    def apply(self, occs: list[Occurrence], labels: dict[int, str], remove_images: bool = False,
              value_regexes: list | None = None) -> bytes:
        pkg = Package(self.data)    # fresh parse: apply can run several times
        units = pkg.units
        by_unit: dict[int, list[tuple[int, int, str]]] = {}
        img_occ: dict[str, list[Occurrence]] = {}
        for o in occs:
            if o.unit < len(units):
                if units[o.unit].kind in ("p", "instr"):
                    by_unit.setdefault(o.unit, []).append((o.start, o.end, f"[{labels[o.value_id]}]"))
            else:
                tu = self.tunits[o.unit]
                if tu.kind == "image":
                    img_occ.setdefault(tu.media, []).append(Occurrence(0, o.start, o.end, o.value_id, o.text))
        for ui, lst in by_unit.items():
            pkg.replace_in_unit(units[ui], lst)
        # generic pass: every remaining text node and descriptive attribute in every XML part
        regs = value_regexes or []
        for name, tree in pkg.trees.items():
            if name in pkg.removed:
                continue
            root = tree.getroot()
            if name.endswith(".rels"):
                for rel in root.findall(f"{{{PKG_REL}}}Relationship"):
                    if rel.get("TargetMode") == "External":
                        tgt = unquote(rel.get("Target", ""))
                        if any(rx.search(tgt) for rx, _ in regs):
                            rel.set("Target", "#")
                continue
            for el in root.iter():
                if not isinstance(el.tag, str):
                    continue
                if el.text and el.text.strip():
                    el.text = _sub_all(el.text, regs)
                for a in list(el.attrib):
                    if a.split("}")[-1] in SAFE_ATTRS:
                        el.set(a, _sub_all(el.get(a), regs))
        _scrub_props(pkg)
        images: dict[str, bytes] = {}
        for n, idoc in self.images.items():
            if remove_images:
                images[n] = _blank_like(idoc)
            elif n in img_occ:
                images[n] = idoc.apply(img_occ[n], labels, out_format=_pil_format(n), keep_orientation=True)
        if remove_images:
            for n in pkg.names:
                if n.startswith("word/media/") and n not in images and IMAGE_RE.search(n):
                    try:
                        from PIL import Image
                        im = Image.open(io.BytesIO(pkg.zin.read(n)))
                        buf = io.BytesIO()
                        Image.new("RGB", im.size, (220, 220, 220)).save(buf, format=im.format or "PNG")
                        images[n] = buf.getvalue()
                    except Exception:
                        pass
        else:
            # keep image bytes but strip EXIF/GPS from photos
            for n in pkg.names:
                if n.startswith("word/media/") and n not in images and re.search(r"\.jpe?g$", n, re.I):
                    images[n] = _strip_exif(pkg.zin.read(n))
        return pkg.serialize(images)

    def output_ext(self) -> str:
        return ".docx"

    def extract_for_check(self, data: bytes, ocr_pages: bool = True) -> list[str]:
        z = zipfile.ZipFile(io.BytesIO(data))
        texts = []
        try:
            pkg = Package(data)
            texts += [u.text for u in pkg.units]
        except UserError:
            pass
        for n in z.namelist():
            if n.endswith(".xml") or n.endswith(".rels"):
                raw = z.read(n).decode("utf-8", "ignore")
                texts.append(raw)
                try:
                    root = etree.fromstring(z.read(n), _parser())
                    texts.append(" ".join(root.itertext()))
                    for el in root.iter():
                        if isinstance(el.tag, str):
                            texts.extend(el.attrib.values())
                except etree.XMLSyntaxError:
                    pass
            elif n.startswith("word/embeddings/"):
                texts.append("EMBEDDED-OBJECT-PRESENT")
        if ocr_pages:
            for n, idoc in self.images.items():
                if n in z.namelist():
                    texts += idoc.extract_for_check(z.read(n))
        return texts


def _pil_format(name: str) -> str:
    ext = name.rsplit(".", 1)[-1].lower()
    return {"jpg": "JPEG", "jpeg": "JPEG", "png": "PNG", "gif": "GIF", "bmp": "BMP", "tif": "TIFF", "tiff": "TIFF",
            "webp": "WEBP"}.get(ext, "PNG")


def _sub_all(s: str, regs: list) -> str:
    for rx, lab in regs:
        s = rx.sub(f"[{lab}]", s)
    return s


def _scrub_props(pkg: Package) -> None:
    core = pkg.trees.get("docProps/core.xml")
    if core is not None:
        for el in core.getroot():
            local = etree.QName(el).localname
            if local in ("creator", "lastModifiedBy", "description", "keywords", "subject", "category",
                         "contentStatus", "identifier", "lastPrinted"):
                el.text = ""
    app = pkg.trees.get("docProps/app.xml")
    if app is not None:
        for el in app.getroot():
            if etree.QName(el).localname in ("Company", "Manager", "HyperlinkBase", "Template"):
                el.text = ""


def _strip_exif(raw: bytes) -> bytes:
    try:
        from PIL import Image
        im = Image.open(io.BytesIO(raw))
        if not im.getexif():
            return raw
        buf = io.BytesIO()
        im.save(buf, format="JPEG", quality=95)
        return buf.getvalue()
    except Exception:
        return raw


def _blank_like(idoc: ImageDoc) -> bytes:
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", idoc.img.size, (220, 220, 220)).save(buf, format=_pil_format(idoc.name))
    return buf.getvalue()
