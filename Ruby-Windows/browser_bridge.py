"""Local HTTP server that receives webpage elements from the browser extension.

Tracks the current browser page's URL + title in addition to element data
so Ruby can know what *page* the user is on, not just that Brave is focused.
"""

import threading
import json
import time
from http.server import HTTPServer, BaseHTTPRequestHandler

_browser_elements = []
_browser_page = {
    "url": "",
    "title": "",
    "last_update": 0.0,
}
_lock = threading.Lock()
PORT = 48833

# If the extension hasn't sent anything in this long, treat the page as stale
# — the user probably closed the browser or switched away from a tab that had
# the content script running.
STALE_AFTER_SEC = 10.0


class BridgeHandler(BaseHTTPRequestHandler):
    def do_POST(self):
        if self.path == "/elements":
            length = int(self.headers.get("Content-Length", 0))
            body = self.rfile.read(length)
            try:
                data = json.loads(body)
                with _lock:
                    global _browser_elements, _browser_page
                    _browser_elements = data.get("elements", []) or []
                    _browser_page = {
                        "url": (data.get("url") or "").strip(),
                        "title": (data.get("title") or "").strip(),
                        "last_update": time.time(),
                    }
            except Exception:
                pass
            self.send_response(200)
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            self.wfile.write(b'{"ok":true}')
        else:
            self.send_response(404)
            self.end_headers()

    def do_GET(self):
        if self.path == "/elements":
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            with _lock:
                self.wfile.write(json.dumps({
                    "elements": _browser_elements,
                    "page": _browser_page,
                }).encode())
        else:
            self.send_response(404)
            self.end_headers()

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "POST, GET, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()

    def log_message(self, format, *args):
        pass  # Suppress logs


def get_browser_elements() -> list[dict]:
    """Get cached webpage elements from the browser extension."""
    with _lock:
        return _browser_elements.copy()


def get_active_browser_page() -> dict:
    """Return {url, title} for the currently-scanned browser page, or None
    if the data is stale / no browser scan has happened recently.

    Honors settings.browser_context_enabled — returns None when the user
    has disabled browser context in the Settings modal, regardless of
    what the extension has posted. That way the planner/executor treats
    the browser like any other app (no page-aware grounding).
    """
    try:
        from settings import settings as _s
        if not _s.get("browser_context_enabled", True):
            return None
    except Exception:
        pass
    with _lock:
        age = time.time() - _browser_page["last_update"]
        if age > STALE_AFTER_SEC or not _browser_page["url"]:
            return None
        return {
            "url": _browser_page["url"],
            "title": _browser_page["title"],
            "age_sec": age,
        }


def is_extension_alive() -> bool:
    """Return True if the browser extension has POSTed data in the last
    STALE_AFTER_SEC seconds. Used by the GUI Help tab status indicator
    and the BrowserExtensionDialog to detect missing installs."""
    with _lock:
        age = time.time() - _browser_page["last_update"]
        return age <= STALE_AFTER_SEC and bool(_browser_page["last_update"])


def start_bridge():
    """Start the bridge server in a background thread."""
    server = HTTPServer(("127.0.0.1", PORT), BridgeHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    print(f"[bridge] Browser bridge running on http://127.0.0.1:{PORT}", flush=True)
