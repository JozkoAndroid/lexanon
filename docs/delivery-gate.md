# antislop Delivery Gate: Lexanon UI v1.0.0 (2026-12-20)

Design Read: desktop review tool for one lawyer, design C "Prehľad" (neutral desk, one colour per kind of
data) with direction A's black label bars for the result, dial ENERGY 1 / RHYTHM 1 / MOTION 1.
Direction source: owner chose C as base and A's bars for "Výsledok".

How it was verified: real UI driven by Playwright (Chromium) against the real engine through the test harness
(`lexanon/app/devserver.py`), plus `file://` load (as WebView2 loads it). The pywebview window itself was not run
here (no Windows desktop); the packaged exe is self-tested in CI.

## Block 1: Hard Gate

| Rule | Result | Evidence |
|---|---|---|
| R-02 em dash | PASS | `grep` for U+2014 in lexanon/ui: 0 hits |
| R-03 layout | PASS (desktop) | Window min size 1024x680 enforced; no element past the viewport at 1024x680 on review and done screens; no mobile layout exists to break. Tap targets: mouse-driven desktop app, smallest control 32px |
| R-17 / R-18 / R-38 | PASS | No statistics, testimonials or invented content. Every number shown is computed from the open documents |
| R-23 assets | PASS | Logo = the word "lexanon" set in Outfit (placeholder). No app icon created; installer uses the default icon until the owner decides |
| R-24 navigation | PASS | No nav links; header buttons open real screens/dialogs |
| R-25 contrast | PASS | Body #1b1d22 on #fff; body 16.9:1; muted #5f636c on #fff 6.0:1, on #eef0f2 5.3:1; accent #c2410c on #fff 5.2:1, on its #fff7f2 card 4.9:1, white on accent 5.2:1 (computed with the WCAG formula). Category colours are fills, never text |
| R-26 / R-35 controls | PASS | Click-through below, no console errors in any run |
| R-27 states | PASS | Empty: no files (start disabled), "Nenašli sa žiadne osobné údaje", no restore keys. Loading: progress screen, "Načítavam náhľad/stranu", "Hľadám...". Error: unsupported/.doc rows, broken PDF (start error and red tab), failed save rows with leaks, page render error |
| R-28 FAQ | PASS | None |
| R-32 keyboard | PASS | Native buttons/inputs/selects; Tab order follows layout; Esc closes both dialogs; visible focus ring (2px ink ring / 1px ink inner ring on fields); focus restored after toggles |
| R-33 patching | PASS | Features written in source; no patch scripts |
| R-34 themes | N/A | Light only, no toggle (see R-21) |
| R-36 claims | PASS | "Spracované v tomto počítači" (true: no network code, firewall block rule). Licences in About checked against PyPI metadata and the model card |
| R-37 direction | PASS | Owner-chosen direction (C + A bars) |
| R-39 semantics | PASS | `cursor:pointer` on all controls, `not-allowed` when disabled; icon button has aria-label; every field has a visible label (panel checkboxes are labelled by their visible code, e.g. OSOBA 1); images have alt; `lang="sk"`, title, header/nav/main, one h1 per visible screen; reduced motion honoured; zoom not blocked |
| R-40 performance | PASS | Page images get width/height and an aspect-ratio placeholder; no third-party scripts; nothing measured, nothing claimed |

## Click-through (R-35)

Obnoviť mená with no keys -> empty message; Späť -> start. Nastavenia -> opens (11 categories); Zrušiť and Esc
close. Vybrať súbory with 6 files -> 4 ok, .doc and .txt rows show reasons; x removes a row. Anonymizovať -> progress
screen, header buttons disabled -> review with 4 tabs (PDF, Word, HEIC photo, rotated 2-page scan), each renders its
pages and marks. Tabs switch file. Výsledok/Originál switch views. Item name -> scrolls to its mark; mark click ->
panel item flashes and its checkbox gets focus. Checkbox off/on -> marks change, total 37 -> 36 -> 37. Code label
click toggles too. Check card Anonymizovať/Ponechať -> card disappears, focus on the item. Add form: empty ->
message; unknown text -> "nenašlo"; real text -> "Nájdené 1x" and marks appear. Zavrieť unsaved -> confirm; Zrušiť
and Esc keep the case; Zavrieť -> start. Uložiť -> verify screen -> Hotovo with 4 files; Otvoriť and Ukázať v
priečinku reach the backend (container has no file opener, so the Slovak error toast shows; Windows uses
os.startfile/explorer). Obnoviť mená v odpovedi -> key preselected, 3 labels restored, Kopírovať -> clipboard
holds the text. Späť / Späť na kontrolu / Nová vec navigate. Settings: category off, keep list, folder radio without
a folder falls back to "vedľa", Uložiť persists (reopened: values kept); Vymazať všetky kľúče -> confirm -> 0 keys.

## Block 2: Purpose-Gate

| Technique | Reason |
|---|---|
| Colour per category (4) | Information encoding chosen by the owner (design C): kind of data visible at a glance; used only on marks and group dots |
| Accent orange | Only for "decide this" and errors |
| Monospace (IBM Plex Mono) | Only for labels such as OSOBA 1, because they are literal tokens written into the output |
| Shadows | Only document sheets (paper on desk), dialogs and toast |
| Icons | None apart from the x on file rows |
| Gradients, glow, glass, grid backgrounds, badges, arrows, illustrations | Not used |
| Motion | Progress bar width and one highlight flash; both stop under reduced motion |

## Block 3: Liveliness

Dials ENERGY 1 / RHYTHM 1 / MOTION 1 declared and held. Focal point: drop zone (start), the document (review),
the saved files (done). One accent (orange decisions). Identity motif: the black bar with a mono label, on the start
sample, the progress bar and the result view.

## Block 4: Craftsmanship and locks

No AI-template layout (two-pane review tool built around the document). Radius: 7-10px controls, 2px label bars.
CTAs are specific ("Anonymizovať 4 súbory", "Uložiť anonymizovanú kópiu", "Obnoviť mená v odpovedi"). No buzzwords.
Light theme only: a document review tool where pages are white paper; no reason for dark mode.
Typefaces: Outfit (UI, clean Slovak diacritics), IBM Plex Serif (document text reads as paper), Plex Mono (labels).

Result: PASS. Not verified here: the real pywebview window on Windows (drag and drop paths, native file dialogs).
