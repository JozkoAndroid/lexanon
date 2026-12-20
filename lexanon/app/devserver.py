"""Test harness only (not shipped): serves the UI over localhost and maps POST /api/<method> to Api.
Lets an automated browser (Playwright) drive the real UI against the real engine.

    python -m lexanon.app.devserver 8765
"""
from __future__ import annotations

import json
import sys
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

from .api import Api
from .main import ui_dir

API = None


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *a, **k):
        super().__init__(*a, directory=str(ui_dir()), **k)

    def log_message(self, *a):
        pass

    def do_POST(self):
        name = self.path.rsplit("/", 1)[-1]
        n = int(self.headers.get("Content-Length") or 0)
        args = json.loads(self.rfile.read(n) or b"[]")
        fn = getattr(API, name, None)
        if not fn or name.startswith("_"):
            self.send_error(404)
            return
        try:
            res = fn(*args)
            body = json.dumps(res, ensure_ascii=False).encode()
            self.send_response(200)
        except Exception as ex:   # surface errors to the test
            body = json.dumps({"__error__": repr(ex)}).encode()
            self.send_response(500)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def main() -> None:
    global API
    API = Api()
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8765
    ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()


if __name__ == "__main__":
    main()
