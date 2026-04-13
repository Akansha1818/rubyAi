"""Agent 3 — Critic: Validates executor results, triggers retries."""


class CriticAgent:
    """Boolean pass/fail validation. No subjective checks."""

    def __init__(self, screen_width: int = 1920, screen_height: int = 1080):
        self.screen_w = screen_width
        self.screen_h = screen_height

    def validate(self, executor_result: dict) -> dict:
        """
        Input:  executor result dict
        Output: {"pass": bool, "reason": str}
        """
        if not executor_result.get("success", False):
            return {"pass": False, "reason": "executor reported failure"}

        if not executor_result.get("element_found", False):
            return {"pass": False, "reason": "element not found on screen"}

        coords = executor_result.get("coordinates", {})
        x = coords.get("x", -1)
        y = coords.get("y", -1)

        if x < 0 or y < 0:
            return {"pass": False, "reason": "negative coordinates"}

        if x > self.screen_w + 50 or y > self.screen_h + 50:
            return {"pass": False, "reason": f"coordinates out of bounds ({x}, {y})"}

        if not executor_result.get("tts_ok", True):
            return {"pass": False, "reason": "TTS failed"}

        return {"pass": True, "reason": "all checks passed"}
