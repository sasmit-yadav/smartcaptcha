"""Local target for the bots in this folder: the backend plus a small form page.

Runs the code in this checkout with the demo key and no database, so nothing
leaves this machine and no real project is touched. Rate limits are off,
because they are not what is being measured.

    python tools/redteam/local/serve.py        # API on 8102, page on 8110
"""
import http.server
import os
import sys
import threading
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
API_PORT, PAGE_PORT = 8102, 8110

os.environ.update(
    DATABASE_URL="postgresql://unused:unused@127.0.0.1:1/unused",
    SECRET_KEY="local-bench-only-secret-key-of-at-least-32-bytes",
    REQUEST_SIGNING_STORE="memory",
    RATE_LIMIT_DISABLED="1",
    RESEND_API_KEY="",
    DEMO_MODE="1",
)


class Page(http.server.BaseHTTPRequestHandler):
    files = {
        "/": (HERE / "page.html", "text/html; charset=utf-8"),
        "/sdk.js": (ROOT / "sdk/dist/veilproof.min.js", "text/javascript"),
    }

    def do_GET(self):
        path, kind = self.files.get(self.path.split("?")[0], (None, None))
        if not path or not path.exists():
            self.send_error(404)
            return
        body = path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_):
        pass


if __name__ == "__main__":
    if not Page.files["/sdk.js"][0].exists():
        sys.exit("Build the SDK first: cd sdk && npm run build")
    pages = http.server.ThreadingHTTPServer(("127.0.0.1", PAGE_PORT), Page)
    threading.Thread(target=pages.serve_forever, daemon=True).start()

    sys.path.insert(0, str(ROOT / "sdk-backend"))
    os.chdir(ROOT / "sdk-backend")
    import uvicorn
    from core import database
    database.init_db = lambda: None  # no database here
    from main import app

    print(f"Page http://127.0.0.1:{PAGE_PORT}  API http://127.0.0.1:{API_PORT}", flush=True)
    uvicorn.run(app, host="127.0.0.1", port=API_PORT, log_level="error")
