"""pytest suite. The end-to-end test runs every synthetic case and reads each output independently.

    pytest -q tests            (about 3 minutes, most of it OCR)
    pytest -q tests -m "not slow"
"""
from __future__ import annotations

import io
import sys
import zipfile
from pathlib import Path

import pymupdf as fitz
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from lexanon.detect import patterns  # noqa: E402
from lexanon.detect.inflect import forms, same_name  # noqa: E402
from lexanon.detect.names import person_parts  # noqa: E402
from lexanon.engine import Case  # noqa: E402
from lexanon.formats.ocr import orientation_score  # noqa: E402
from lexanon.model import Cat  # noqa: E402
from lexanon.service import build_output, open_document, save_document  # noqa: E402


# ---------------------------------------------------------------- validators and grammar

def test_birth_number_checksum():
    assert patterns.rc_valid("780312/4208")
    assert patterns.rc_valid("855904/6100")
    assert not patterns.rc_valid("780312/4209")


def test_iban_checksum():
    assert patterns.iban_valid("SK3112000000198742637541")
    assert patterns.iban_valid("DE89370400440532013000")
    assert not patterns.iban_valid("SK3112000000198742637542")


def test_slovak_case_forms():
    assert {"Nováka", "Novákovi", "Novákom"} <= forms("Novák")
    assert {"Kováčovej", "Kováčovou"} <= forms("Kováčová")
    assert same_name("Petra", "Peter")


def test_nominative_first_name_wins():
    # "Mária" is a name of its own, not the genitive of "Mário"
    assert person_parts("Mária Kováčová") == ({"Mária"}, {"Kováčová"})


def test_orientation_score_separates_text_from_noise():
    assert orientation_score("Ja, dolu podpísaná Zuzana Horváthová, trvale bytom Štúrova 7") >= 3
    assert orientation_score("EAOUJEAJOH EUEZNZ 9707 TT OT SUP ANA Aynepejuod") == 0


# ---------------------------------------------------------------- engine

def _case_from_text(text: str) -> Case:
    doc = fitz.open()
    page = doc.new_page()
    page.insert_font(fontname="sf", fontfile=str(ROOT / "lexanon" / "ui" / "fonts" / "IBMPlexSerif-Regular.ttf"))
    page.insert_textbox(fitz.Rect(50, 50, 545, 800), text, fontname="sf", fontsize=10)
    case = Case()
    case.docs.append(open_document("t.pdf", doc.tobytes()))
    case.analyze()
    return case


def test_inflected_mentions_share_one_label():
    case = _case_from_text("Predávajúci: Ján Novák, nar. 12. 3. 1978.\nKúpnu cenu uhradí pánovi Novákovi.")
    persons = [v for v in case.values.values() if v.cat == Cat.PERSON and v.count]
    assert len(persons) == 1 and persons[0].count == 2


def test_signature_block_names_are_separate_people():
    case = _case_from_text("Predávajúci: Ján Novák\nKupujúca: Mária Kováčová\n\nNOVÁK Ján\nMária Kováčová")
    occ = case.active_occurrences(0)
    texts = [o.text for o in occ]
    assert "Mária Kováčová" in texts and texts.count("Mária Kováčová") == 2
    assert all("\n" not in t for t in texts)


def test_keep_list_spares_a_name():
    case = Case()
    case.settings.keep = ["Ján Novák"]
    doc = fitz.open()
    doc.new_page().insert_text((50, 80), "Predávajúci: Ján Novák, tel. 0905 318 274", fontname="helv", fontsize=10)
    case.docs.append(open_document("t.pdf", doc.tobytes()))
    case.analyze()
    novak = [v for v in case.values.values() if v.cat == Cat.PERSON][0]
    assert not novak.enabled and novak.kept_by_setting


# ---------------------------------------------------------------- PDF redaction quality

def test_text_after_redaction_stays_in_place():
    """Regression: PyMuPDF 2.x shifts the text after a redaction left by one glyph."""
    doc = fitz.open()
    doc.new_page().insert_text((56, 100), "r. c. 780312/4208, trvale bytom", fontname="helv", fontsize=10.5)
    before = {w[4]: w[0] for w in fitz.open(stream=doc.tobytes(), filetype="pdf")[0].get_text("words")}
    case = Case()
    case.docs.append(open_document("t.pdf", doc.tobytes()))
    case.analyze()
    out = fitz.open(stream=build_output(case, 0), filetype="pdf")[0]
    after = {w[4]: w[0] for w in out.get_text("words")}
    assert abs(after["trvale"] - before["trvale"]) < 0.5
    assert "780312/4208," not in after and "780312/4208" not in out.get_text()


def test_leak_check_refuses_unsafe_output(tmp_path, monkeypatch):
    case = _case_from_text("Klient: Ján Novák, r. č. 780312/4208")
    doc = case.docs[0]
    monkeypatch.setattr(type(doc), "apply", lambda self, *a, **k: self.work)   # "forgets" to redact
    monkeypatch.setattr(type(doc), "fix", lambda self, data, leaks: data)
    res = save_document(case, 0, tmp_path)
    assert not res.ok and res.leaks and not list(tmp_path.iterdir())


def test_output_has_no_metadata_or_hidden_text(tmp_path):
    src = fitz.open()
    page = src.new_page()
    page.insert_text((56, 100), "Ján Novák, nar. 12. 3. 1978", fontname="helv", fontsize=10)
    page.insert_text((56, 140), "skrytý Novák", fontname="helv", fontsize=10, render_mode=3)
    src.set_metadata({"author": "Ján Novák", "title": "Novák"})
    case = Case()
    case.docs.append(open_document("Novák.pdf", src.tobytes()))
    case.analyze()
    res = save_document(case, 0, tmp_path)
    assert res.ok
    out = fitz.open(res.out_path)
    assert "Novák" not in str(out.metadata) and "Novák" not in out[0].get_text()
    assert "Novák" not in Path(res.out_path).name


def test_docx_tracked_changes_and_comments_are_gone(tmp_path):
    from gen_docs import cz_lawsuit_docx
    case = Case()
    case.docs.append(open_document("Žaloba.docx", cz_lawsuit_docx()))
    case.analyze()
    res = save_document(case, 0, tmp_path)
    assert res.ok
    z = zipfile.ZipFile(io.BytesIO(Path(res.out_path).read_bytes()))
    names = z.namelist()
    body = z.read("word/document.xml").decode()
    assert "w:del " not in body and "w:delText" not in body
    assert not any("comments" in n for n in names)
    assert "Svobod" not in z.read("docProps/core.xml").decode()


# ---------------------------------------------------------------- end to end

@pytest.mark.slow
def test_all_synthetic_cases_end_to_end():
    import evaluate
    results = evaluate.run(verbose=False)
    problems = {name: r for name, r in results.items() if not r["saved"] or r["missed"] or r["over"]}
    assert not problems, problems


def test_birth_number_typo_and_account_context():
    from lexanon.detect.patterns import detect_birth_numbers
    got = lambda t: [(t[m.start:m.end], m.confidence) for m in detect_birth_numbers(t)]
    assert got("Ján, r. č. 780312/1235, bytom") == [("780312/1235", "high")]   # labelled, checksum typo
    assert got("číslo 780312/1235 v texte") == [("780312/1235", "check")]      # unlabelled: she decides
    assert got("na účet 780312/1100") == []                                     # bank account, not a person
    assert got("zmluva č. 2023/1234") == []


@pytest.mark.skipif(sys.platform != "win32", reason="DPAPI exists only on Windows")
def test_restore_keys_are_encrypted_on_disk(tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    from lexanon.app import keystore
    kid = keystore.KeyStore().save(["zmluva.pdf"], {"OSOBA 1": "Ján Novák"})
    raw = next((tmp_path / "Lexanon" / "keys").glob("*.lxk")).read_bytes()
    assert b"Nov" not in raw and "Novák".encode() not in raw
    assert keystore.KeyStore().get(kid)["mapping"]["OSOBA 1"] == "Ján Novák"
    assert keystore.KeyStore().get("../../x") is None
