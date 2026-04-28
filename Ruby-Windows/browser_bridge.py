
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
        pass

def get_browser_elements() -> list[dict]:
    with _lock:
        return _browser_elements.copy()

def get_active_browser_page() -> dict:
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
    with _lock:
        age = time.time() - _browser_page["last_update"]
        return age <= STALE_AFTER_SEC and bool(_browser_page["last_update"])

def start_bridge():
    server = HTTPServer(("127.0.0.1", PORT), BridgeHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    print(f"[bridge] Browser bridge running on http://127.0.0.1:{PORT}", flush=True)
