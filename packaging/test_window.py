"""Clicks through the installed app's real window on Windows (CI only), through the WebView2 debugging port:
interface loaded from file:// and connected to the engine -> add a PDF, a scan and a Word file -> Anonymizovať
-> review -> Uložiť -> every saved file passed the leak check. Usage: python test_window.py <Lexanon.exe>"""
import ctypes
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from docx import Document                     # noqa: E402
from playwright.sync_api import sync_playwright  # noqa: E402

from lexanon.app.selftest import TEXT, _pdfs  # noqa: E402

PORT = 9333


def ok(cond, what):
    print(("ok    " if cond else "FAIL  ") + what, flush=True)
    if not cond:
        raise SystemExit(1)


def main() -> None:
    exe = sys.argv[1]
    work = Path(tempfile.mkdtemp(prefix="lexanon ui "))     # space in the path, like real folders
    text_pdf, scan_pdf = _pdfs()
    (work / "zmluva.pdf").write_bytes(text_pdf)
    (work / "sken zmluvy.pdf").write_bytes(scan_pdf)
    d = Document()
    d.add_paragraph(TEXT)
    d.save(work / "zmluva.docx")
    inputs = [str(p) for p in sorted(work.iterdir())]

    env = dict(os.environ, LEXANON_TEST_DEBUG_PORT=str(PORT))
    proc = subprocess.Popen([exe], env=env)
    try:
        for _ in range(60):
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{PORT}/json/version", timeout=2)
                break
            except OSError:
                time.sleep(1)
        ok(proc.poll() is None, "window: Lexanon.exe running")
        h = ctypes.windll.kernel32.OpenMutexW(0x00100000, False, "LexanonRunning")   # SYNCHRONIZE
        ok(bool(h), 'window: "running" mutex present (setup/uninstall ask to close Lexanon)')
        ctypes.windll.kernel32.CloseHandle(h)

        with sync_playwright() as pw:
            browser = pw.chromium.connect_over_cdp(f"http://127.0.0.1:{PORT}")
            page = None
            for _ in range(30):
                allp = [p for c in browser.contexts for p in c.pages]
                pages = [p for p in allp if p.url.endswith("index.html")]
                if pages:
                    page = pages[0]
                    break
                time.sleep(1)
            if page is None:      # show what the window has instead
                print(urllib.request.urlopen(f"http://127.0.0.1:{PORT}/json/list", timeout=5).read().decode())
                for i, p in enumerate(allp):
                    print("page", i, p.url, p.title())
                    p.screenshot(path=f"window-{i}.png")
            ok(page is not None, "window: interface page open")
            errors = []
            page.on("console", lambda m: m.type == "error" and errors.append(m.text))
            page.on("pageerror", lambda e: errors.append(str(e)))
            ok(page.evaluate("location.protocol") == "file:", "interface loaded from disk (file://), no local web server")
            page.wait_for_function("typeof S !== 'undefined' && !!S.info && S.info.formats.includes('.docx')", timeout=30000)
            ok(True, "interface connected to the engine (formats: %s)" % ", ".join(page.evaluate("S.info.formats")))

            page.evaluate("async (p) => addPicked(await api.describe_paths(p))", inputs)
            picked = page.evaluate("S.picked.map(f => [f.name, f.error])")
            print(json.dumps(picked, ensure_ascii=False))
            ok(len(picked) == 3 and all(not e for _, e in picked), "3 files accepted (PDF, scan, Word)")

            page.click("#btnStart")
            page.wait_for_function("S.screen === 'review' || !!document.querySelector('#startErr:not([hidden])')", timeout=300000)
            ok(page.evaluate("S.screen") == "review", "Anonymizovať -> review screen")
            files = page.evaluate("S.rev.files.map(f => [f.name, f.error || ''])")
            print(json.dumps(files, ensure_ascii=False))
            ok(all(not e for _, e in files), "every file analysed without error")
            found = page.evaluate("S.rev.groups.reduce((n, g) => n + g.items.length, 0)")
            ok(found >= 4, f"personal data found in the review list ({found} values)")

            page.click("#btnSave")
            page.wait_for_function("S.screen === 'done'", timeout=600000)
            res = page.evaluate("api.saved_results()")
            print(json.dumps(res, ensure_ascii=False)[:2000])
            ok(page.evaluate("S.saved") is True, "Uložiť -> done screen, every saved file passed the leak check")
            ok(not errors, "no JavaScript errors" + (": " + "; ".join(errors) if errors else ""))
            browser.close()
        outputs = [p for p in work.iterdir() if str(p) not in inputs]
        ok(len(outputs) >= 3, f"anonymized copies written next to the originals: {[p.name for p in outputs]}")
    finally:
        subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True)


if __name__ == "__main__":
    main()
