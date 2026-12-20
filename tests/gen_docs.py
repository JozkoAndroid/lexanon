"""Synthetic test documents with planted personal data. All people and numbers are invented.

Each case: file name, bytes, MUST_GO (must not survive anywhere in the output),
MUST_STAY (must still be readable: amounts, contract dates, statutes, courts).
"""
from __future__ import annotations

import io
import random
from pathlib import Path

import pymupdf as fitz
from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parents[1]
SERIF = str(ROOT / "lexanon" / "ui" / "fonts" / "IBMPlexSerif-Regular.ttf")
SERIF_B = str(ROOT / "lexanon" / "ui" / "fonts" / "IBMPlexSerif-Bold.ttf")

SK_CONTRACT = """KÚPNA ZMLUVA
uzavretá podľa § 588 a nasl. Občianskeho zákonníka

Predávajúci: Ján Novák, nar. 12. 3. 1978, r. č. 780312/4208, trvale bytom Hlavná 12, 811 01 Bratislava, č. OP EA123456, e-mail: jan.novak@pobox.sk
Kupujúca: Mária Kováčová, rod. Horváthová, nar. 4. 9. 1985, r. č. 855904/6100, trvale bytom Mierová 48, 040 01 Košice, tel. +421 905 318 274

Čl. I Predmet zmluvy
1. Predávajúci je výlučným vlastníkom osobného motorového vozidla Škoda Octavia Combi, rok výroby 2019, EČV BA-482XY, VIN TMBJG7NE5K0123456.
2. Predávajúci touto zmluvou predáva vozidlo kupujúcej a kupujúca ho kupuje do svojho výlučného vlastníctva.

Čl. II Kúpna cena
1. Kúpna cena bola dohodnutá na sumu 14 500 EUR (slovom: štrnásťtisícpäťsto eur).
2. Kupujúca uhradí kúpnu cenu pánovi Novákovi na účet IBAN SK31 1200 0000 1987 4263 7541 najneskôr do 15. 1. 2027.
3. Pani Kováčová prevezme vozidlo v sídle predávajúceho. Spor vedený pod sp. zn. 5C/123/2024 na Okresnom súde Bratislava I nie je dotknutý.

Čl. III Záverečné ustanovenia
1. Podpisy zmluvných strán overil JUDr. Peter Šimon, notár so sídlom v Bratislave.
2. Zmluva je vyhotovená v dvoch rovnopisoch.

V Bratislave, dňa 2. 12. 2026

NOVÁK Ján                                   Mária Kováčová
predávajúci                                 kupujúca"""

SK_GO = ["Ján Novák", "Novák", "Novákovi", "NOVÁK", "780312/4208", "12. 3. 1978", "Hlavná 12", "811 01",
         "EA123456", "jan.novak@pobox.sk", "Mária Kováčová", "Kováčová", "Horváthová", "4. 9. 1985", "855904/6100",
         "Mierová 48", "040 01", "905 318 274", "BA-482XY", "TMBJG7NE5K0123456", "SK31 1200 0000 1987 4263 7541",
         "5C/123/2024", "Peter Šimon", "Šimon"]
SK_STAY = ["14 500 EUR", "15. 1. 2027", "588 a nasl", "Občianskeho zákonníka", "Škoda Octavia", "2. 12. 2026",
           "Okresnom súde Bratislava I", "KÚPNA ZMLUVA"]

DE_LETTER = """Rechtsanwaltskanzlei
Herrn Hans Müller
Goethestraße 5
80331 München

Sehr geehrter Herr Müller,

in der Sache Müller ./. Schneider GmbH (Az. 12 O 345/24) teilen wir mit, dass unser Mandant Hans Müller, geb. 03.04.1965,
wohnhaft in der Goethestraße 5, 80331 München, die Forderung in Höhe von 8.250,00 EUR bestreitet.
Bitte überweisen Sie den Betrag auf das Konto IBAN DE89 3704 0044 0532 0130 00.
Steuer-ID: 12 345 678 901, Tel. +49 89 1234567, E-Mail: h.mueller@web.de.
Die Frist nach § 276 ZPO endet am 31.01.2027.

Mit freundlichen Grüßen"""
DE_GO = ["Hans Müller", "Müller", "03.04.1965", "Goethestraße 5", "80331", "DE89 3704 0044 0532 0130 00",
         "12 345 678 901", "1234567", "h.mueller@web.de", "12 O 345/24"]
DE_STAY = ["8.250,00 EUR", "§ 276 ZPO", "31.01.2027", "Schneider GmbH"]

EN_LETTER = """WITNESS STATEMENT
Full name: John Smith
Date of birth: 12 March 1980
Address: 22 Baker Street, London NW1 6XE
Phone: +44 20 7946 0958   Email: john.smith@example.com
Passport no. 123456789

I, John Smith, confirm that on 3 May 2026 I met Mrs Sarah Johnson at the office. Mr Smith paid GBP 1,200 on that day.
The claim under section 14 of the Sale of Goods Act 1979 is disputed."""
EN_GO = ["John Smith", "Smith", "12 March 1980", "22 Baker Street", "NW1 6XE", "7946 0958", "john.smith@example.com",
         "123456789", "Sarah Johnson", "Johnson"]
EN_STAY = ["3 May 2026", "GBP 1,200", "Sale of Goods Act 1979", "WITNESS STATEMENT"]

POA_PHOTO = """PLNOMOCENSTVO

Ja, dolu podpísaná Zuzana Horváthová,
nar. 21. 6. 1990, r. č. 905621/0108,
trvale bytom Štúrova 7, 949 01 Nitra,
splnomocňujem advokátsku kanceláriu
na zastupovanie vo veci vymáhania
pohľadávky vo výške 2 300 EUR.

V Nitre dňa 10. 11. 2026
Zuzana Horváthová"""
POA_GO = ["Zuzana Horváthová", "Horváthová", "21. 6. 1990", "905621/0108", "Štúrova 7", "949 01"]
POA_STAY = ["PLNOMOCENSTVO", "2 300 EUR", "10. 11. 2026"]

CZ_GO = ["Petr Svoboda", "Svoboda", "Svobodovi", "5. 6. 1982", "820605/0105", "Veveří 14", "602 00", "+420 777 123 456",
         "Jana Dvořáková", "Dvořáková", "petr.svoboda@seznam.cz", "Karel Veselý", "Veselý", "Ostrovní 9"]
CZ_STAY = ["120 000 Kč", "§ 2048 občanského zákoníku", "Městský soud v Brně", "30. 9. 2026"]


def _pdf_from_text(text: str, fontsize: float = 10.5) -> bytes:
    doc = fitz.open()
    page = doc.new_page()
    page.insert_font(fontname="sf", fontfile=SERIF)
    rect = fitz.Rect(56, 56, page.rect.width - 56, page.rect.height - 56)
    rc = page.insert_textbox(rect, text, fontname="sf", fontsize=fontsize, lineheight=1.35)
    assert rc >= 0, "text does not fit"
    doc.set_metadata({"author": "Ján Novák", "title": "Zmluva Novák", "subject": "Kováčová"})
    return doc.tobytes()


def _text_image(text: str, width=1700, size=34, photo=False) -> Image.Image:
    font = ImageFont.truetype(SERIF, size)
    lines = text.split("\n")
    h = 140 + len(lines) * int(size * 1.6)
    im = Image.new("RGB", (width, h), (250, 249, 245) if photo else "white")
    d = ImageDraw.Draw(im)
    y = 80
    for ln in lines:
        d.text((110, y), ln, fill=(20, 20, 25), font=font)
        y += int(size * 1.6)
    if photo:
        rnd = random.Random(7)
        im = im.rotate(1.2, expand=True, fillcolor=(120, 110, 100))
        px = im.load()
        for _ in range(60000):
            x, y = rnd.randrange(im.width), rnd.randrange(im.height)
            v = rnd.randrange(180, 255)
            px[x, y] = (v, v, v - 10)
        im = im.filter(ImageFilter.GaussianBlur(0.8))
        # vignette-ish darker paper edge
        im = im.resize((int(im.width * 0.85), int(im.height * 0.85)))
    return im


def sk_contract_pdf() -> bytes:
    return _pdf_from_text(SK_CONTRACT)


def sk_contract_scan() -> bytes:
    """The same contract printed and scanned: page is only an image."""
    src = fitz.open(stream=sk_contract_pdf(), filetype="pdf")
    pix = src[0].get_pixmap(dpi=200)
    im = Image.frombytes("RGB", (pix.width, pix.height), pix.samples).rotate(0.6, fillcolor="white")
    im = im.filter(ImageFilter.GaussianBlur(0.5))
    buf = io.BytesIO()
    im.save(buf, format="JPEG", quality=80)
    doc = fitz.open()
    page = doc.new_page(width=src[0].rect.width, height=src[0].rect.height)
    page.insert_image(page.rect, stream=buf.getvalue())
    return doc.tobytes()


def de_letter_pdf() -> bytes:
    return _pdf_from_text(DE_LETTER)


def en_statement_pdf() -> bytes:
    return _pdf_from_text(EN_LETTER)


def poa_photo_jpg() -> bytes:
    im = _text_image(POA_PHOTO, photo=True)
    exif = Image.Exif()
    exif[0x010F] = "Apple"           # Make
    exif[0x0110] = "iPhone 15"       # Model
    exif[0x013B] = "Zuzana Horváthová"  # Artist
    buf = io.BytesIO()
    im.save(buf, format="JPEG", quality=88, exif=exif)
    return buf.getvalue()


def _png_with_text(text: str) -> bytes:
    im = _text_image(text, width=1100, size=30)
    buf = io.BytesIO()
    im.save(buf, format="PNG")
    return buf.getvalue()


def cz_lawsuit_docx() -> bytes:
    """Czech lawsuit in Word: split runs, table, header/footer, tracked changes, comment, footnote-like text,
    picture of an ID with text, hyperlink, core properties."""
    import docx
    from docx.oxml.ns import qn
    from docx.oxml import OxmlElement
    from docx.shared import Pt, Inches

    d = docx.Document()
    d.core_properties.author = "Petr Svoboda"
    d.core_properties.title = "Žaloba Svoboda"
    d.core_properties.comments = "pro Jana Dvořáková"
    sec = d.sections[0]
    sec.header.paragraphs[0].text = "Věc: Petr Svoboda proti Jana Dvořáková"
    sec.footer.paragraphs[0].text = "Kontakt žalobce: +420 777 123 456"

    d.add_heading("ŽALOBA O ZAPLACENÍ 120 000 Kč", level=1)
    d.add_paragraph("Městský soud v Brně")
    p = d.add_paragraph("Žalobce: ")
    # name split into several runs with different formatting (how Word really stores text)
    r = p.add_run("Pe"); r.bold = True
    r = p.add_run("tr Svo"); r.bold = True
    r = p.add_run("boda"); r.bold = True
    p.add_run(", nar. 5. 6. 1982, r. č. 820605/0105, bytem Veveří 14, 602 00 Brno, e-mail petr.svoboda@seznam.cz")
    d.add_paragraph("Žalovaná: Jana Dvořáková, bytem Ostrovní 9, Praha 1")

    t = d.add_table(rows=2, cols=2)
    t.cell(0, 0).text = "Jméno a příjmení"
    t.cell(0, 1).text = "Karel Veselý"
    t.cell(1, 0).text = "Role"
    t.cell(1, 1).text = "svědek"

    p = d.add_paragraph("Žalovaná se zavázala zaplatit panu Svobodovi částku podle § 2048 občanského zákoníku do 30. 9. 2026.")
    # tracked deletion that still contains a name (must never come back)
    p2 = d.add_paragraph("Dlužná částka byla potvrzena ")
    dele = OxmlElement("w:del"); dele.set(qn("w:id"), "1"); dele.set(qn("w:author"), "Petr Svoboda")
    dele.set(qn("w:date"), "2026-11-01T10:00:00Z")
    dr = OxmlElement("w:r"); dt = OxmlElement("w:delText"); dt.set(qn("xml:space"), "preserve")
    dt.text = "panem Petrem Svobodou osobně "
    dr.append(dt); dele.append(dr); p2._p.append(dele)
    ins = OxmlElement("w:ins"); ins.set(qn("w:id"), "2"); ins.set(qn("w:author"), "Petr Svoboda")
    ins.set(qn("w:date"), "2026-11-01T10:00:00Z")
    ir = OxmlElement("w:r"); it = OxmlElement("w:t"); it.text = "písemně."
    ir.append(it); ins.append(ir); p2._p.append(ins)
    # comment mentioning a person
    try:
        para = d.add_paragraph("Návrh na předběžné opatření.")
        d.add_comment(para.runs, text="Zavolat Jana Dvořáková", author="Petr Svoboda", initials="PS")
    except Exception:
        pass
    # picture of a document containing personal data
    d.add_paragraph("Příloha: kopie dokladu")
    d.add_picture(io.BytesIO(_png_with_text("OBČANSKÝ PRŮKAZ\nPetr Svoboda\nnar. 5. 6. 1982\nVeveří 14, 602 00 Brno")),
                  width=Inches(4))
    # external hyperlink with a name in the URL
    part = d.part
    rid = part.relate_to("mailto:petr.svoboda@seznam.cz", "http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink", is_external=True)
    hp = d.add_paragraph("Kontakt: ")
    hl = OxmlElement("w:hyperlink"); hl.set(qn("r:id"), rid)
    hr = OxmlElement("w:r"); ht = OxmlElement("w:t"); ht.text = "napsat e-mail"; hr.append(ht); hl.append(hr)
    hp._p.append(hl)
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


SK_EXEC = """UZNESENIE
Okresný súd Žilina vo veci oprávneného: Tomáš Kováč, nar. 2. 7. 1975, bytom Hollého 21, 010 01 Žilina,
proti povinnej: Eva Baranová, nar. 15. 1. 1988, bytom Pri parku 3, 036 01 Martin, takto rozhodol:
Návrh oprávneného sa zamieta. Proti tomuto uzneseniu je prípustné odvolanie do 15 dní.
V Žiline dňa 3. 11. 2026
Mgr. Lucia Hrušková, sudkyňa"""
SK_EXEC_GO = ["Tomáš Kováč", "Kováč", "2. 7. 1975", "Hollého 21", "010 01", "Eva Baranová", "Baranová", "15. 1. 1988",
              "Pri parku 3", "036 01", "Lucia Hrušková", "Hrušková"]
SK_EXEC_STAY = ["UZNESENIE", "Okresný súd Žilina", "15 dní", "3. 11. 2026"]

FORM_NOTE = "Klient Ján Novák volal z 0905 318 274"

EN_DOCX_GO = ["Oliver Bennett", "Bennett", "14 Elm Road", "M14 5RT", "07700 900123", "o.bennett@mail.co.uk",
              "Emily Clarke", "Clarke", "4 April 1979", "QQ 12 34 56 C"]
EN_DOCX_STAY = ["TENANCY AGREEMENT", "GBP 950", "1 January 2027"]


def _scan_page_image(text: str, w_pt: float = 595, h_pt: float = 842) -> Image.Image:
    src = fitz.open()
    page = src.new_page(width=w_pt, height=h_pt)
    page.insert_font(fontname="sf", fontfile=SERIF)
    page.insert_textbox(fitz.Rect(56, 56, w_pt - 56, h_pt - 56), text, fontname="sf", fontsize=10.5, lineheight=1.35)
    pix = page.get_pixmap(dpi=200)
    im = Image.frombytes("RGB", (pix.width, pix.height), pix.samples).rotate(-0.4, fillcolor="white")
    return im.filter(ImageFilter.GaussianBlur(0.5))


def rotated_scan_pdf() -> bytes:
    """Two scanned pages: page 1 lies sideways, page 2 is stored sideways with /Rotate so it displays upright."""
    doc = fitz.open()
    im1 = _scan_page_image(SK_EXEC).rotate(90, expand=True)          # sideways, landscape page
    b1 = io.BytesIO(); im1.save(b1, format="JPEG", quality=80)
    p1 = doc.new_page(width=842, height=595)
    p1.insert_image(p1.rect, stream=b1.getvalue())
    im2 = _scan_page_image(POA_PHOTO).rotate(-90, expand=True)
    b2 = io.BytesIO(); im2.save(b2, format="JPEG", quality=80)
    p2 = doc.new_page(width=842, height=595)
    p2.insert_image(p2.rect, stream=b2.getvalue())
    p2.set_rotation(90)
    return doc.tobytes()


def mixed_pdf_with_form() -> bytes:
    """Text page with an embedded picture of an ID, a form field, a sticky note and metadata."""
    doc = fitz.open(stream=sk_contract_pdf(), filetype="pdf")
    page = doc[0]
    png = _png_with_text("PREUKAZ TOTOŽNOSTI\nJán Novák\nnar. 12. 3. 1978\nč. OP EA123456")
    page.insert_image(fitz.Rect(330, 600, 540, 720), stream=png)
    w = fitz.Widget()
    w.field_name = "klient"
    w.field_type = fitz.PDF_WIDGET_TYPE_TEXT
    w.field_value = "Ján Novák"
    w.rect = fitz.Rect(56, 740, 250, 760)
    page.add_widget(w)
    page.add_text_annot((300, 760), FORM_NOTE)
    return doc.tobytes()


def en_tenancy_docx() -> bytes:
    import docx
    d = docx.Document()
    d.core_properties.author = "Oliver Bennett"
    d.add_heading("TENANCY AGREEMENT", level=1)
    d.add_paragraph("Landlord: Oliver Bennett, 14 Elm Road, Manchester M14 5RT, tel. 07700 900123, "
                    "email o.bennett@mail.co.uk")
    d.add_paragraph("Tenant: Ms Emily Clarke, born 4 April 1979, National Insurance number QQ 12 34 56 C")
    d.add_paragraph("The rent is GBP 950 per month, first payment due on 1 January 2027. Mr Bennett will "
                    "return the deposit to Ms Clarke at the end of the tenancy.")
    t = d.add_table(rows=1, cols=2)
    t.cell(0, 0).text = "Signed (landlord)"
    t.cell(0, 1).text = "O. Bennett"
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def poa_photo_exif_rotated() -> bytes:
    """Phone photo whose pixels are sideways and whose EXIF says how to turn it (orientation 6)."""
    im = _text_image(POA_PHOTO, photo=True).rotate(90, expand=True)
    exif = Image.Exif()
    exif[0x0112] = 6
    exif[0x010F] = "Samsung"
    buf = io.BytesIO()
    im.save(buf, format="JPEG", quality=88, exif=exif)
    return buf.getvalue()


def poa_photo_heic() -> bytes:
    import pillow_heif
    pillow_heif.register_heif_opener()
    im = _text_image(POA_PHOTO, photo=True)
    buf = io.BytesIO()
    im.save(buf, format="HEIF", quality=90)
    return buf.getvalue()


CASES = [
    ("Kúpna zmluva Novák.pdf", sk_contract_pdf, SK_GO, SK_STAY),
    ("sken zmluvy Novak.pdf", sk_contract_scan, SK_GO, SK_STAY),
    ("Brief Müller.pdf", de_letter_pdf, DE_GO, DE_STAY),
    ("statement_smith.pdf", en_statement_pdf, EN_GO, EN_STAY),
    ("fotka plnomocenstva.jpg", poa_photo_jpg, POA_GO, POA_STAY),
    ("Žaloba Svoboda.docx", cz_lawsuit_docx, CZ_GO, CZ_STAY),
    ("sken otočený.pdf", rotated_scan_pdf, SK_EXEC_GO + POA_GO, SK_EXEC_STAY + POA_STAY),
    ("zmluva s formulárom.pdf", mixed_pdf_with_form, SK_GO, SK_STAY),
    ("Tenancy Bennett.docx", en_tenancy_docx, EN_DOCX_GO, EN_DOCX_STAY),
    ("IMG_2041.jpg", poa_photo_exif_rotated, POA_GO, POA_STAY),
    ("IMG_2042.heic", poa_photo_heic, POA_GO, POA_STAY),
]


if __name__ == "__main__":
    out = ROOT / "tests" / "samples"
    out.mkdir(exist_ok=True)
    for name, fn, _, _ in CASES:
        (out / name).write_bytes(fn())
        print("wrote", name)
