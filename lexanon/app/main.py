"""Lexanon desktop app: one window (WebView2 on Windows), no server, no network."""
from __future__ import annotations

import json
import logging
import multiprocessing
import sys
from pathlib import Path


def ui_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys._MEIPASS) / "lexanon" / "ui"  # type: ignore[attr-defined]
    return Path(__file__).resolve().parents[1] / "ui"


def _message(text: str) -> None:
    """Native message box (used when the window itself cannot start)."""
    if sys.platform == "win32":
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, text, "Lexanon", 0x10)
    else:
        print(text, file=sys.stderr)


def run() -> None:
    if sys.platform == "win32":
        # the web view only shows local pages; keep Edge WebView2 from background network activity
        import os
        os.environ.setdefault("WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS",
                              "--disable-background-networking --disable-component-update --no-pings")
    import webview
    from webview.dom import DOMEventHandler

    from .api import Api
    from .keystore import data_dir

    logging.basicConfig(filename=str(data_dir() / "lexanon.log"), level=logging.WARNING,
                        format="%(asctime)s %(levelname)s %(message)s")
    api = Api()
    window = webview.create_window("Lexanon", url=str(ui_dir() / "index.html"), js_api=api,
                                   width=1360, height=860, min_size=(1024, 680), background_color="#eef0f2")
    api._window = window

    def on_drop(e):
        files = (e.get("dataTransfer") or {}).get("files", [])
        paths = [f["pywebviewFullPath"] for f in files if f.get("pywebviewFullPath")]
        missing = [f.get("name", "") for f in files if not f.get("pywebviewFullPath")]
        window.evaluate_js(f"window.lx && window.lx.droppedPaths({json.dumps(paths)}, {json.dumps(missing)})")

    def on_loaded():
        window.dom.document.events.dragover += DOMEventHandler(lambda e: None, True, True)
        window.dom.document.events.drop += DOMEventHandler(on_drop, True, True)

    window.events.loaded += on_loaded
    # private_mode: no cookies/cache written by the web view; http_server off: files load from disk.
    # On Windows only WebView2 can run this interface; without it pywebview would fall back to Internet Explorer.
    try:
        webview.start(private_mode=True, debug=False, gui="edgechromium" if sys.platform == "win32" else None)
    except Exception:
        logging.exception("window failed to start")
        _message("Lexanon sa nepodarilo spustiť, lebo v počítači chýba súčasť Microsoft Edge WebView2 Runtime.\n\n"
                 "Stiahnite ju zadarmo zo stránky Microsoftu (vyhľadajte „WebView2 Runtime“), "
                 "nainštalujte ju a Lexanon spustite znova.")


def main() -> None:
    multiprocessing.freeze_support()   # OCR worker processes in the packaged app
    if len(sys.argv) > 1 and sys.argv[1] == "--selftest":
        from .selftest import run as selftest
        sys.exit(selftest(sys.argv[2] if len(sys.argv) > 2 else "selftest.json"))
    run()


if __name__ == "__main__":
    main()
