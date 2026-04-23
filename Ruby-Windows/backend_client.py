"""HTTP client for the Ruby backend proxy."""

import json
import os

import requests

# Backend URL — configurable via environment variable. Defaults to
# localhost during development. For production builds, either:
#   (a) deploy ruby-api to Azure and flip this default to
#       "https://ruby-api.azurewebsites.net", OR
#   (b) ship the built .exe with RUBY_BACKEND_URL baked into a .env
#       loaded on startup.
BACKEND_URL = os.environ.get(
    "RUBY_BACKEND_URL", "http://localhost:3000"
)

TIMEOUT = 8  # seconds — fail fast


class BackendClient:
    """Sends requests to the Ruby backend proxy."""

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

    def get_steps(self, app_name: str, command: str, screenshot_base64: str = None,
                  ui_element_names: list = None, current_url: str = "",
                  page_title: str = "", web_context: str = "") -> dict:
        """POST /api/steps — get step-by-step guidance.

        Optional browser context (current_url + page_title) helps the planner
        give page-specific steps. Optional web_context is fresh doc text
        from a Tavily search — used as fallback when the first plan fails.
        """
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
        """POST /api/search-steps — expert knowledge steps with UI element matching.

        Browser context + optional web_context same as get_steps.
        """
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
        """POST /api/search-web — Tavily-backed web search for docs fallback.

        Returns {answer: str, sources: [{url, title, content}]}. Never raises
        on transient errors — returns {answer: "", sources: [], error: "..."}.
        """
        body = {"query": query, "max_results": max_results}
        if include_domains:
            body["include_domains"] = include_domains
        return self._post("/api/search-web", body)

    def match_element(self, target: str, candidates: list, app_name: str,
                      context: str = "") -> dict:
        """POST /api/match-element — LLM picks the best candidate by index.

        Used as a fallback when the local strict matcher fails. The LLM
        returns an index into the candidates list (or -1 if none match).
        Returns {index: int, reason: str}. Never raises — on error returns
        {index: -1, reason: "..."}.
        """
        return self._post("/api/match-element", {
            "target": target,
            "candidates": candidates[:30],  # cap to keep prompt small
            "app_name": app_name,
            "context": context or "",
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

    def get_target_aliases(self, target: str, app_name: str) -> list:
        """POST /api/target-aliases — ask the backend LLM for 3–6 common
        UI label variants a given target might appear as. Used to expand
        one target into multiple candidate exact matches before fuzzy
        scoring. Returns a list of strings; never raises.
        """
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
        """POST /api/describe-elements — ONE vision call returns rich
        descriptions for ALL steps at once. Used for browser apps where
        DOM labels are unreliable — the client then re-matches each
        description against the live DOM scan.

        Returns {descriptions: list[str]} — same length as `steps`, in order.
        Never raises — on error returns empty strings per step so caller
        can fall back to plain DOM matching.
        """
        return self._post("/api/describe-elements", {
            "screenshot_base64": screenshot_base64,
            "steps": steps[:8],  # backend cap
            "app_name": app_name,
        })

    def transcribe_audio(self, audio_base64: str, fmt: str = "wav",
                         prompt: str = "", language: str = "en",
                         timeout: float = 30.0) -> dict:
        """POST /api/transcribe — send audio to Groq Whisper via the backend.

        Returns {text: str, segments: list}. Never raises — on error returns
        {text: "", segments: [], error: "..."} so callers can fall back.
        """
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
