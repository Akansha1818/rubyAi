
import http.server
import json
import secrets
import socket
import threading
import urllib.parse
import webbrowser

import keyring
import requests

SERVICE_NAME = "ruby"
REFRESH_KEY = "refresh_token"
USER_KEY = "user_json"
LOGIN_TIMESTAMP_KEY = "login_timestamp"
SESSION_MAX_AGE_DAYS = 30

class AuthClient:
    def __init__(self, backend_url: str = "http://localhost:3000"):
        self._backend = backend_url.rstrip("/")
        self._access_token: str | None = None
        self._user: dict | None = None
        self.last_signin_reason: str = ""

    @property
    def is_signed_in(self) -> bool:
        return self._user is not None and self._access_token is not None

    @property
    def user(self) -> dict | None:
        return self._user

    @property
    def email(self) -> str:
        return (self._user or {}).get("email", "")

    def auth_header(self) -> dict:
        if self._access_token:
            return {"Authorization": f"Bearer {self._access_token}"}
        return {}

    def load_session(self) -> bool:
        import time as _time

        refresh = keyring.get_password(SERVICE_NAME, REFRESH_KEY)
        if not refresh:
            return False

        login_ts = keyring.get_password(SERVICE_NAME, LOGIN_TIMESTAMP_KEY)
        if login_ts:
            try:
                age_days = (_time.time() - float(login_ts)) / 86400
                if age_days > SESSION_MAX_AGE_DAYS:
                    print(f"[auth] Session expired ({age_days:.0f} days old, max {SESSION_MAX_AGE_DAYS})", flush=True)
                    self._clear_keyring()
                    return False
            except (ValueError, TypeError):
                pass

        try:
            resp = requests.post(
                f"{self._backend}/api/auth/refresh",
                json={"refresh_token": refresh},
                timeout=10,
            )
        except requests.RequestException:
            cached = keyring.get_password(SERVICE_NAME, USER_KEY)
            if cached:
                try:
                    self._user = json.loads(cached)
                    self._access_token = "__offline__"
                    return True
                except json.JSONDecodeError:
                    pass
            return False

        if resp.status_code != 200:
            self._clear_keyring()
            return False

        data = resp.json()
        self._access_token = data.get("access_token", "")
        self._user = data.get("user", {})
        keyring.set_password(SERVICE_NAME, REFRESH_KEY, data.get("refresh_token", refresh))
        keyring.set_password(SERVICE_NAME, USER_KEY, json.dumps(self._user))
        return True

    def sign_in_email(self, email: str, password: str) -> tuple[bool, str]:
        self.last_signin_reason = ""
        try:
            resp = requests.post(
                f"{self._backend}/api/auth/signin",
                json={"email": email, "password": password},
                timeout=15,
            )
        except requests.RequestException as e:
            return False, f"Couldn't reach the server: {e}"

        if resp.status_code != 200:
            try:
                body = resp.json()
            except Exception:
                body = {}
            self.last_signin_reason = body.get("reason", "") or ""
            return False, body.get("error", "Sign in failed")

        return self._handle_auth_response(resp.json())

    def sign_up_email(self, email: str, password: str) -> tuple[bool, str, bool]:
        try:
            resp = requests.post(
                f"{self._backend}/api/auth/signup",
                json={"email": email, "password": password},
                timeout=15,
            )
        except requests.RequestException as e:
            return False, f"Couldn't reach the server: {e}", False

        if resp.status_code != 200:
            return False, resp.json().get("error", "Sign up failed"), False

        data = resp.json()
        if data.get("needs_verification"):
            return False, "", True
        if data.get("message"):
            return False, data["message"], False
        ok, err = self._handle_auth_response(data)
        return ok, err, False

    def verify_email_otp(self, email: str, token: str) -> tuple[bool, str]:
        try:
            resp = requests.post(
                f"{self._backend}/api/auth/verify-otp",
                json={"email": email, "token": token},
                timeout=15,
            )
        except requests.RequestException as e:
            return False, f"Couldn't reach the server: {e}"
        if resp.status_code != 200:
            try:
                return False, resp.json().get("error", "Invalid code")
            except Exception:
                return False, "Invalid code"
        return self._handle_auth_response(resp.json())

    def forgot_password(self, email: str) -> tuple[bool, str]:
        try:
            resp = requests.post(
                f"{self._backend}/api/auth/forgot-password",
                json={"email": email},
                timeout=15,
            )
        except requests.RequestException as e:
            return False, f"Couldn't reach the server: {e}"
        if resp.status_code != 200:
            try:
                return False, resp.json().get("error", "Could not send reset code")
            except Exception:
                return False, "Could not send reset code"
        return True, ""

    def reset_password(self, email: str, token: str, new_password: str) -> tuple[bool, str]:
        try:
            resp = requests.post(
                f"{self._backend}/api/auth/reset-password",
                json={"email": email, "token": token, "new_password": new_password},
                timeout=20,
            )
        except requests.RequestException as e:
            return False, f"Couldn't reach the server: {e}"
        if resp.status_code != 200:
            try:
                return False, resp.json().get("error", "Invalid code or password")
            except Exception:
                return False, "Invalid code or password"
        return self._handle_auth_response(resp.json())

    def resend_email_otp(self, email: str) -> tuple[bool, str]:
        try:
            resp = requests.post(
                f"{self._backend}/api/auth/resend-otp",
                json={"email": email},
                timeout=15,
            )
        except requests.RequestException as e:
            return False, f"Couldn't reach the server: {e}"
        if resp.status_code != 200:
            try:
                return False, resp.json().get("error", "Could not resend")
            except Exception:
                return False, "Could not resend"
        return True, ""

    def sign_in_oauth(self, provider: str = "google") -> tuple[bool, str]:
        state = secrets.token_urlsafe(32)
        port = self._free_port()
        tokens: dict = {}
        done = threading.Event()

        class _Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self_):
                parsed = urllib.parse.urlparse(self_.path)
                params = urllib.parse.parse_qs(parsed.query)
                if params.get("state", [""])[0] != state:
                    self_.send_response(400)
                    self_.end_headers()
                    return
                tokens["access_token"] = params.get("access_token", [""])[0]
                tokens["refresh_token"] = params.get("refresh_token", [""])[0]
                self_.send_response(200)
                self_.send_header("Content-Type", "text/html")
                self_.end_headers()
                self_.wfile.write(
                    b"<html><body style='font-family:sans-serif;text-align:center;"
                    b"padding:48px;background:#F6F2EC;color:#1C1A17'>"
                    b"<h2>You're signed in to Ruby</h2>"
                    b"<p>You can close this tab.</p>"
                    b"<script>setTimeout(()=>window.close(),2000)</script>"
                    b"</body></html>"
                )
                done.set()

            def log_message(self_, *a, **kw):
                pass

        server = http.server.HTTPServer(("127.0.0.1", port), _Handler)
        threading.Thread(target=server.handle_request, daemon=True).start()

        url = (
            f"{self._backend}/api/auth/oauth/start"
            f"?provider={provider}&state={state}&port={port}"
        )
        webbrowser.open(url)

        if not done.wait(timeout=120):
            try:
                server.server_close()
            except Exception:
                pass
            return False, "Sign in timed out. Please try again."

        if not tokens.get("access_token"):
            return False, "No token received from OAuth."

        self._access_token = tokens["access_token"]
        keyring.set_password(SERVICE_NAME, REFRESH_KEY, tokens.get("refresh_token", ""))

        try:
            resp = requests.get(
                f"{self._backend}/api/auth/me",
                headers=self.auth_header(),
                timeout=10,
            )
            if resp.status_code == 200:
                self._user = resp.json().get("user", {})
                keyring.set_password(SERVICE_NAME, USER_KEY, json.dumps(self._user))
                return True, ""
        except Exception:
            pass

        return True, ""

    def sign_out(self):
        self._clear_keyring()
        self._access_token = None
        self._user = None

    def _handle_auth_response(self, data: dict) -> tuple[bool, str]:
        import time as _time
        self._access_token = data.get("access_token", "")
        self._user = data.get("user", {})
        if data.get("refresh_token"):
            keyring.set_password(SERVICE_NAME, REFRESH_KEY, data["refresh_token"])
        if self._user:
            keyring.set_password(SERVICE_NAME, USER_KEY, json.dumps(self._user))
        keyring.set_password(SERVICE_NAME, LOGIN_TIMESTAMP_KEY, str(_time.time()))
        return True, ""

    def _clear_keyring(self):
        for key in (REFRESH_KEY, USER_KEY, LOGIN_TIMESTAMP_KEY):
            try:
                keyring.delete_password(SERVICE_NAME, key)
            except keyring.errors.PasswordDeleteError:
                pass

    @staticmethod
    def _free_port() -> int:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.bind(("127.0.0.1", 0))
            return s.getsockname()[1]
