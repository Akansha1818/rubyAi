"""HTTP client for the Halo backend proxy."""

import json
import os

import requests

# Backend URL — configurable via environment variable
BACKEND_URL = os.environ.get(
    "HALO_BACKEND_URL", "http://localhost:3000"
)

TIMEOUT = 8  # seconds — fail fast


class BackendClient:
    """Sends requests to the Halo backend proxy."""

    def __init__(self, base_url: str = BACKEND_URL):
        self.base_url = base_url.rstrip("/")
        self.session = requests.Session()
        self.session.headers.update({"Content-Type": "application/json"})

    def get_vision(self, screenshot_base64: str, active_app: str) -> dict:
        """POST /api/vision — get UI elements from a screenshot."""
        return self._post("/api/vision", {
            "screenshot_base64": screenshot_base64,
            "active_app": active_app,
        })

    def get_steps(self, app_name: str, command: str, screenshot_base64: str = None, ui_element_names: list = None) -> dict:
        """POST /api/steps — get step-by-step guidance."""
        body = {"app_name": app_name, "command": command}
        if screenshot_base64:
            body["screenshot_base64"] = screenshot_base64
        if ui_element_names:
            body["ui_element_names"] = ui_element_names
        return self._post("/api/steps", body)

    def search_steps(self, app_name: str, command: str, ui_element_names: list) -> dict:
        """POST /api/search-steps — expert knowledge steps with UI element matching."""
        return self._post("/api/search-steps", {
            "app_name": app_name,
            "command": command,
            "ui_element_names": ui_element_names,
        })

    def get_video_steps(self, transcript: str, app_name: str, segments: list = None) -> dict:
        """POST /api/video-steps — extract UI steps from a tutorial transcript.

        Optionally include Whisper segment-level timestamps so the LLM can
        return a timestamp per step (used to extract the right frame).
        """
        body = {"transcript": transcript, "app_name": app_name}
        if segments:
            body["segments"] = segments
        return self._post("/api/video-steps", body)

    def get_vision_step(self, frame_base64: str, narration_context: str, app_name: str) -> dict:
        """POST /api/vision-step — identify the UI element at one tutorial frame.

        Returns {target_element: str, confidence: float}.
        """
        return self._post("/api/vision-step", {
            "frame_base64": frame_base64,
            "narration_context": narration_context,
            "app_name": app_name,
        })

    def classify_stop(self, transcript: str, context: str) -> dict:
        """POST /api/classify-stop — is this utterance a stop command?

        Used during exclusive modes (video learning, recording) where we
        only want to respond to stop/cancel, not any other intent.
        Returns {action: 'stop' | 'ignore'}.
        """
        return self._post("/api/classify-stop", {
            "transcript": transcript,
            "context": context,
        })

    def resolve_conflict(self, transcript: str, existing_name: str, attempted_name: str) -> dict:
        """POST /api/resolve-conflict — classify a user response to a duplicate-routine prompt.

        Returns {action: 'keep'|'rename'|'cancel'|'unclear', new_name?: str}.
        """
        return self._post("/api/resolve-conflict", {
            "transcript": transcript,
            "existing_name": existing_name,
            "attempted_name": attempted_name,
        })

    def parse_command(self, transcript: str, active_app: str,
                      guidance_active: bool = False, current_task: str = "") -> dict:
        """POST /api/parse-command — parse a voice command.

        When guidance_active=True, the response also includes a "relation"
        field ("replace" | "queue" | "none") used to decide whether a
        mid-guidance utterance should abandon the current task or follow it.
        """
        return self._post("/api/parse-command", {
            "transcript": transcript,
            "active_app": active_app,
            "guidance_active": guidance_active,
            "current_task": current_task,
        })

    def _post(self, endpoint: str, body: dict) -> dict:
        """Make a POST request to the backend."""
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
