
import json
import os

import requests

BACKEND_URL = os.environ.get(
    "RUBY_BACKEND_URL", "http://localhost:3000"
)

TIMEOUT = 8

class BackendClient:

    def __init__(self, base_url: str = BACKEND_URL):
        self.base_url = base_url.rstrip("/")
        self.session = requests.Session()
        self.session.headers.update({"Content-Type": "application/json"})

    def get_vision(self, screenshot_base64: str, active_app: str) -> dict:
        return self._post("/api/vision", {
            "screenshot_base64": screenshot_base64,
            "active_app": active_app,
        })

    def get_steps(self, app_name: str, command: str, screenshot_base64: str = None,
                  ui_element_names: list = None, current_url: str = "",
                  page_title: str = "", web_context: str = "") -> dict:
        body = {"app_name": app_name, "command": command}
        if screenshot_base64:
            body["screenshot_base64"] = screenshot_base64
        if ui_element_names:
            body["ui_element_names"] = ui_element_names
        if current_url:
            body["current_url"] = current_url
        if page_title:
            body["page_title"] = page_title
        if web_context:
            body["web_context"] = web_context
        return self._post("/api/steps", body)

    def search_steps(self, app_name: str, command: str, ui_element_names: list,
                     current_url: str = "", page_title: str = "",
                     web_context: str = "") -> dict:
        body = {
            "app_name": app_name,
            "command": command,
            "ui_element_names": ui_element_names,
        }
        if current_url:
            body["current_url"] = current_url
        if page_title:
            body["page_title"] = page_title
        if web_context:
            body["web_context"] = web_context
        return self._post("/api/search-steps", body)

    def search_web(self, query: str, max_results: int = 3,
                   include_domains: list = None) -> dict:
        body = {"query": query, "max_results": max_results}
        if include_domains:
            body["include_domains"] = include_domains
        return self._post("/api/search-web", body)

    def match_element(self, target: str, candidates: list, app_name: str,
                      context: str = "") -> dict:
        return self._post("/api/match-element", {
            "target": target,
            "candidates": candidates[:30],
            "app_name": app_name,
            "context": context or "",
        })

    def get_video_steps(self, transcript: str, app_name: str, segments: list = None) -> dict:
        body = {"transcript": transcript, "app_name": app_name}
        if segments:
            body["segments"] = segments
        return self._post("/api/video-steps", body)

    def get_vision_step(self, frame_base64: str, narration_context: str, app_name: str) -> dict:
        return self._post("/api/vision-step", {
            "frame_base64": frame_base64,
            "narration_context": narration_context,
            "app_name": app_name,
        })

    def get_target_aliases(self, target: str, app_name: str) -> list:
        try:
            resp = self._post("/api/target-aliases", {
                "target": target, "app_name": app_name,
            })
            aliases = resp.get("aliases", []) if isinstance(resp, dict) else []
            return [a for a in aliases if isinstance(a, str) and a.strip()]
        except Exception as e:
            print(f"[backend] get_target_aliases failed: {e}", flush=True)
            return []

    def describe_elements(self, screenshot_base64: str, steps: list, app_name: str = "") -> dict:
        return self._post("/api/describe-elements", {
            "screenshot_base64": screenshot_base64,
            "steps": steps[:8],
            "app_name": app_name,
        })

    def transcribe_audio(self, audio_base64: str, fmt: str = "wav",
                         prompt: str = "", language: str = "en",
                         timeout: float = 30.0) -> dict:
        try:
            url = f"{self.base_url}/api/transcribe"
            resp = self.session.post(
                url,
                json={
                    "audio_base64": audio_base64,
                    "format": fmt,
                    "prompt": prompt or "",
                    "language": language,
                },
                timeout=timeout,
            )
            resp.raise_for_status()
            return resp.json()
        except requests.exceptions.Timeout:
            print("[backend] Timeout calling /api/transcribe", flush=True)
            return {"text": "", "segments": [], "error": "timeout"}
        except requests.exceptions.ConnectionError:
            print("[backend] Connection error calling /api/transcribe", flush=True)
            return {"text": "", "segments": [], "error": "unreachable"}
        except Exception as e:
            print(f"[backend] transcribe_audio error: {e}", flush=True)
            return {"text": "", "segments": [], "error": str(e)}

    def classify_stop(self, transcript: str, context: str) -> dict:
        return self._post("/api/classify-stop", {
            "transcript": transcript,
            "context": context,
        })

    def classify_tutorial_content(self, transcript: str) -> dict:
        return self._post("/api/classify-tutorial-content", {
            "transcript": transcript,
        })

    def classify_rename_response(self, transcript: str, current_name: str) -> dict:
        return self._post("/api/classify-rename-response", {
            "transcript": transcript,
            "current_name": current_name,
        })

    def describe_image(self, image_base64: str, intent: str = "describe",
                       intent_arg: str = "", app_name: str = "") -> dict:
        body = {"image_base64": image_base64, "intent": intent}
        if intent_arg:
            body["intent_arg"] = intent_arg
        if app_name:
            body["app_name"] = app_name
        return self._post("/api/describe-image", body)

    def clipboard_action(self, text: str, action: str,
                         language: str = "", style: str = "",
                         instruction: str = "") -> dict:
        body = {"text": text, "action": action}
        if language:
            body["language"] = language
        if style:
            body["style"] = style
        if instruction:
            body["instruction"] = instruction
        return self._post("/api/clipboard-action", body)

    def resolve_conflict(self, transcript: str, existing_name: str, attempted_name: str) -> dict:
        return self._post("/api/resolve-conflict", {
            "transcript": transcript,
            "existing_name": existing_name,
            "attempted_name": attempted_name,
        })

    def parse_command(self, transcript: str, active_app: str,
                      guidance_active: bool = False, current_task: str = "") -> dict:
        return self._post("/api/parse-command", {
            "transcript": transcript,
            "active_app": active_app,
            "guidance_active": guidance_active,
            "current_task": current_task,
        })

    def _post(self, endpoint: str, body: dict) -> dict:
        url = f"{self.base_url}{endpoint}"
        try:
            resp = self.session.post(url, json=body, timeout=TIMEOUT)
            resp.raise_for_status()
            return resp.json()
        except requests.exceptions.Timeout:
            print(f"[backend] Timeout calling {endpoint}")
            return {"error": "Backend timeout"}
        except requests.exceptions.ConnectionError:
            print(f"[backend] Connection error calling {endpoint}")
            return {"error": "Backend unreachable"}
        except Exception as e:
            print(f"[backend] Error calling {endpoint}: {e}")
            return {"error": str(e)}
