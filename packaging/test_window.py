"""Clicks through the installed app's real window on Windows (CI only), over the WebView2 debugging port (CDP):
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
import websocket                 # noqa: E402  (websocket-client)

from lexanon.app.selftest import TEXT, _pdfs  # noqa: E402

PORT = 9333
sys.stdout.reconfigure(encoding="utf-8")   # Windows console default (cp1252) cannot print Slovak letters


class Page:
    """Minimal Chrome DevTools Protocol client for one page (Runtime.evaluate, screenshots, JS errors)."""

    def __init__(self, ws_url: str):
        self.ws = websocket.create_connection(ws_url, timeout=900, suppress_origin=True)
        self.n = 0
        self.errors: list[str] = []
        self._call("Runtime.enable")

    def _call(self, method: str, **params):
        self.n += 1
        self.ws.send(json.dumps({"id": self.n, "method": method, "params": params}))
        while True:
            m = json.loads(self.ws.recv())
            if m.get("id") == self.n:
                return m.get("result", {})
            if m.get("method") == "Runtime.exceptionThrown":
                self.errors.append(json.dumps(m["params"]["exceptionDetails"])[:500])
            elif m.get("method") == "Runtime.consoleAPICalled" and m["params"].get("type") == "error":
                self.errors.append(" ".join(str(a.get("value", a.get("description", ""))) for a in m["params"]["args"]))

    def eval(self, expr: str):
        r = self._call("Runtime.evaluate", expression=expr, awaitPromise=True, returnByValue=True)
        if "exceptionDetails" in r:
            raise RuntimeError(json.dumps(r["exceptionDetails"])[:1000])
        return r["result"].get("value")

    def wait(self, expr: str, seconds: float) -> bool:
        end = time.time() + seconds
        while time.time() < end:
            if self.eval(f"!!({expr})"):
                return True
            time.sleep(0.5)
        return False

    def screenshot(self, path: str) -> None:
        import base64
        Path(path).write_bytes(base64.b64decode(self._call("Page.captureScreenshot")["data"]))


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

        page = None
        for _ in range(30):     # the app runs WebView2 in private mode: find its page in the target list
            targets = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{PORT}/json/list", timeout=5).read())
            hits = [t for t in targets if t.get("type") == "page" and t.get("url", "").endswith("index.html")]
            if hits:
                page = Page(hits[0]["webSocketDebuggerUrl"])
                break
            time.sleep(1)
        if page is None:
            print(json.dumps(targets, indent=1))
            for i, t in enumerate(x for x in targets if x.get("type") == "page"):
                Page(t["webSocketDebuggerUrl"]).screenshot(f"window-{i}.png")
        ok(page is not None, "window: interface page open")
        try:
            ok(page.eval("location.protocol") == "file:", "interface loaded from disk (file://), no local web server")
            ok(page.wait("typeof S !== 'undefined' && !!S.info && S.info.formats.includes('.docx')", 30),
               "interface connected to the engine")

            page.eval(f"(async () => addPicked(await api.describe_paths({json.dumps(inputs)})))()")
            picked = page.eval("S.picked.map(f => [f.name, f.error])")
            print(json.dumps(picked, ensure_ascii=False))
            ok(len(picked) == 3 and all(not e for _, e in picked), "3 files accepted (PDF, scan, Word)")

            page.eval("document.getElementById('btnStart').click()")
            page.wait("S.screen === 'review' || !!document.querySelector('#startErr:not([hidden])')", 300)
            ok(page.eval("S.screen") == "review", "Anonymizovať -> review screen")
            files = page.eval("S.rev.files.map(f => [f.name, f.error || ''])")
            print(json.dumps(files, ensure_ascii=False))
            ok(all(not e for _, e in files), "every file analysed without error")
            found = page.eval("S.rev.groups.reduce((n, g) => n + g.items.length, 0)")
            ok(found >= 4, f"personal data found in the review list ({found} values)")

            page.eval("document.getElementById('btnSave').click()")
            page.wait("S.screen === 'done'", 600)
            print(json.dumps(page.eval("api.saved_results()"), ensure_ascii=False)[:2000])
            ok(page.eval("S.saved") is True, "Uložiť -> done screen, every saved file passed the leak check")
            ok(not page.errors, "no JavaScript errors" + (": " + "; ".join(page.errors) if page.errors else ""))
        except BaseException:
            page.screenshot("window-0.png")
            raise
        outputs = [p for p in work.iterdir() if str(p) not in inputs]
        ok(len(outputs) >= 3, f"anonymized copies written next to the originals: {[p.name for p in outputs]}")
    finally:
        subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True)


if __name__ == "__main__":
    main()
