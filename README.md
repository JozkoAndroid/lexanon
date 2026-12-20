# Lexanon

Offline anonymizer for legal documents on Windows. It replaces names, addresses, birth dates, birth numbers,
ID and account numbers, phone numbers and e-mails with labels (OSOBA 1, ADRESA 2, ...) so a document can be used
with AI tools. Everything runs on the PC; nothing is uploaded. Interface in Slovak; documents in Slovak, Czech,
German and English.

## How it protects the data

- **Real removal, not black paint.** In PDFs the text under every box is deleted from the file (MuPDF redaction),
  scanned pages are rebuilt, metadata, hidden text, comments, annotations and form fields are removed. In Word files
  the text itself is replaced; tracked changes, comments and document properties are cleaned.
- **Every save is checked.** After writing, Lexanon reads the new file again (text layer, metadata, every object,
  and OCR of scanned pages) and looks for every value it was supposed to remove. If anything is still readable it
  tries to fix it, checks again, and refuses to save if it is still there.
- **Offline.** No network code. The installer adds a Windows Firewall rule that blocks `Lexanon.exe` in both
  directions. The window is Microsoft Edge WebView2 showing local files only.
- **Restoring names.** The label-to-name key for each case is stored encrypted for the Windows user (DPAPI) in
  `%APPDATA%\Lexanon\keys` and deleted after 90 days. "Obnoviť mená" puts the real names back into an AI answer.

## Limits (read before relying on it)

- Detection is automatic and can miss things. Review the highlighted document before saving; anything missing can
  be added by hand and is then found everywhere.
- Handwritten text, signatures and stamps are not recognized. Use "Odstrániť všetky obrázky" in settings if a
  document carries them as images.
- Scans and photos depend on OCR quality: blurred or very small text may be misread.
- Restored names stay in the basic form (nominative) even where the AI answer uses another grammatical case.

## Install (pre Danielu)

1. Stiahnite `Lexanon-setup.exe` (GitHub, záložka Releases).
2. Spustite ho. Windows môže zobraziť modré upozornenie: kliknite na **Ďalšie informácie** a potom na tlačidlo
   **Spustiť** (inštalátor nie je podpísaný plateným certifikátom).
3. Lexanon nájdete v ponuke Štart. Ak hlási chýbajúci WebView2, nainštalujte „Microsoft Edge WebView2 Runtime“
   zo stránky Microsoftu (na Windows 11 už býva súčasťou systému).
4. Odinštalovanie: Nastavenia > Aplikácie > Nainštalované aplikácie > Lexanon > Odinštalovať. Odstráni program,
   odkazy aj pravidlo brány firewall; na nastavenia a kľúče na obnovu sa opýta. Uložené anonymizované súbory zostanú.

## Build

The installer is built by GitHub Actions (`.github/workflows/build-windows.yml`) on every push to `main` and on
`v*` tags (tags also create a release). Steps: export the name model to ONNX, run all tests on Windows including
the full anonymization test set, build with PyInstaller, run the packaged app's self-test
(`Lexanon.exe --selftest report.json`), then build the installer with Inno Setup and test it for real
(`packaging/test_installer.ps1`: install, update over it, self-test and window start of the installed app,
uninstall, then check that program folder, shortcuts, firewall rules, the Installed apps entry and user data are gone).

Local development (Python 3.13):

```bash
python -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
python packaging/fetch_tessdata.py                 # OCR data, hash-checked
pip install -r requirements-export.txt && python packaging/export_model.py models/ner   # once, separate venv recommended
python -m pytest -q                                # unit tests + full test set
python tests/evaluate.py                           # detailed report per test document
python -m lexanon.app.main                         # the app (needs a desktop)
```

`PyMuPDF` is pinned to 1.27.2.3: in 2.x the text after a redaction shifts by one glyph, so punctuation slides under
the box (covered by a test).

## License

AGPL-3.0, because the app bundles PyMuPDF (AGPL-3.0). See `LICENSE` and `THIRD_PARTY.md`.
