"""Local HTTP server that receives webpage elements from the browser extension."""

import threading
import json
from http.server import HTTPServer, BaseHTTPRequestHandler

_browser_elements = []
_lock = threading.Lock()
PORT = 48833


class BridgeHandler(BaseHTTPRequestHandler):
    def do_POST(self):
        if self.path == "/elements":
            length = int(self.headers.get("Content-Length", 0))
            body = self.rfile.read(length)
            try:
                data = json.loads(body)
                with _lock:
                    global _browser_elements
                    _browser_elements = data.get("elements", [])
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
                self.wfile.write(json.dumps({"elements": _browser_elements}).encode())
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


def start_bridge():
    """Start the bridge server in a background thread."""
    server = HTTPServer(("127.0.0.1", PORT), BridgeHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    print(f"[bridge] Browser bridge running on http://127.0.0.1:{PORT}", flush=True)
