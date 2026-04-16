"""Agent 2 — Executor: Finds UI elements, speaks, then moves cursor."""

from memory import MemoryStore
from ui_elements import find_element_by_name
from overlay import HaloOverlay
from voice_output import VoiceOutputManager
from backend_client import BackendClient
from screen_capture import grab_screen_b64


class ExecutorAgent:
    """Flow: Find element → Speak instruction → Move cursor."""

    def __init__(self, overlay: HaloOverlay, voice: VoiceOutputManager,
                 memory: MemoryStore, backend: BackendClient | None = None):
        self.overlay = overlay
        self.voice = voice
        self.memory = memory
        self.backend = backend
        self.cancelled = False
        # Index of the step the session intro already announced — executor
        # won't re-speak it. Set by app.py before starting the loop.
        self.intro_spoken_index = 0

    def cancel(self):
        self.cancelled = True

    def reset(self):
        self.cancelled = False

    def execute(self, step_index: int, step_text: str, target_name: str,
                app_name: str, all_elements: list[dict],
                strict_match: bool = False,
                recorded_xy: tuple | None = None) -> dict:
        """Find the target element, speak the step, move the cursor.

        strict_match: when True, use the strict element matcher (whole-word
        match + wrapper-prefix rejection + LLM fallback). Used ONLY for
        video-learned routine replays where the narrator said a specific
        word and we must not fuzzy-match to wrapper-prefixed labels like
        "More Options". For regular guide flows and recorded-routine replay,
        strict_match is False (loose matching, more permissive).
        """
        self.reset()
        result = {
            "success": False,
            "element_found": False,
            "coordinates": {"x": 0, "y": 0},
            "tts_ok": True,
            "matched_label": "",  # what UI element actually matched
        }

        if self.cancelled:
            return result

        # STEP 1: Find the element FIRST (fast — no speech yet)
        cx, cy = 0, 0
        found = False

        # Replay fast-path: target label "point (x, y)" means the recorder
        # stored raw coords because no UI element matched at record time.
        # Skip UI lookup and vision — go straight to the coordinates.
        if target_name and target_name.startswith("point ("):
            try:
                inside = target_name[target_name.index("(") + 1:target_name.rindex(")")]
                px, py = inside.split(",")
                cx, cy = int(px.strip()), int(py.strip())
                found = True
                print(f"[executor] RAW COORDS ({cx}, {cy})", flush=True)
                target_name = ""  # Suppress element_found logging — it's unmatched
            except (ValueError, IndexError):
                pass

        if target_name and not found:
            # Recorded routine fast path: trust the recorder over the cache.
            # The recorder captured the user's actual click. The element
            # cache may hold stale or fuzzy-matched coordinates from a
            # previous bad vision/UIA match. Use recorded coords directly.
            if recorded_xy and (recorded_xy[0] or recorded_xy[1]):
                cx, cy = int(recorded_xy[0]), int(recorded_xy[1])
                found = True
                print(f"[executor] RECORDED ({cx}, {cy}) for '{target_name}'", flush=True)

        if target_name and not found:
            # Check memory cache
            confidence = self.memory.get_element_confidence(app_name, target_name)
            cached = self.memory.get_element_coords(app_name, target_name)

            # In STRICT mode (video-learned routines), skip the element
            # memory cache. Cached coordinates were populated by the loose
            # matcher and may point at the wrong button ("More Options"
            # at the title bar instead of File → Options at bottom-left).
            # Always re-scan in strict mode for correctness.
            if not strict_match and confidence > 0.85 and cached:
                cx, cy = cached
                found = True
                print(f"[executor] CACHED ({cx}, {cy})", flush=True)
            else:
                # UI Automation lookup — strict mode uses whole-word
                # matching + LLM fallback for video routines.
                matched = find_element_by_name(
                    target_name,
                    all_elements,
                    strict=strict_match,
                    backend=self.backend if strict_match else None,
                    app_name=app_name,
                    context=step_text,
                )
                if matched:
                    matched_label = matched.get("label", "") or ""
                    # Reject obviously-junk matches: super long labels (browser
                    # tab titles, full URLs, etc.) — a real UI element label
                    # for "File" / "Options" / "Save" is short.
                    looks_like_trash = (
                        len(matched_label) > 60
                        or "youtube" in matched_label.lower()
                        or "memory usage" in matched_label.lower()
                        or "http://" in matched_label.lower()
                        or "https://" in matched_label.lower()
                    )
                    if looks_like_trash:
                        print(f"[executor] rejected trash UIA match: '{matched_label[:80]}'", flush=True)
                        matched = None
                    else:
                        cx, cy = matched["x"], matched["y"]
                        found = True
                        result["matched_label"] = matched_label
                        print(f"[executor] FOUND ({cx}, {cy}) '{matched_label}'", flush=True)
                if not found and recorded_xy and (recorded_xy[0] or recorded_xy[1]):
                    # Recorded routine fallback: the user actually clicked here
                    # at record time. Trust it before falling through to vision.
                    cx, cy = int(recorded_xy[0]), int(recorded_xy[1])
                    found = True
                    print(f"[executor] RECORDED FALLBACK ({cx}, {cy}) for '{target_name}'", flush=True)

                if not found:
                    # Vision fallback — only if a backend is available, the UI
                    # scan isn't empty, AND the user hasn't disabled it in settings.
                    try:
                        from settings import settings as _settings
                        vision_enabled = _settings.get("vision_fallback_enabled", True)
                    except Exception:
                        vision_enabled = True
                    if self.backend and len(all_elements) > 0 and vision_enabled:
                        print(f"[executor] '{target_name}' miss — trying vision", flush=True)
                        shot = grab_screen_b64()
                        if shot:
                            vresult = self.backend.get_vision(shot, app_name)
                            velems = vresult.get("elements", []) if isinstance(vresult, dict) else []
                            # Filter hallucinations — real UI labels are short and
                            # don't contain prompt-like syntax ("->", "[1]", etc)
                            velems = [
                                e for e in velems
                                if isinstance(e, dict)
                                and isinstance(e.get("label"), str)
                                and len(e["label"]) <= 40
                                and "->" not in e["label"]
                                and "[" not in e["label"]
                                and isinstance(e.get("x"), (int, float))
                                and isinstance(e.get("y"), (int, float))
                            ]
                            vmatch = find_element_by_name(target_name, velems) if velems else None
                            if vmatch:
                                cx, cy = int(vmatch["x"]), int(vmatch["y"])
                                # Reject (0,0) and other obviously-junk coordinates
                                if cx <= 5 and cy <= 5:
                                    print(f"[executor] vision returned junk coords ({cx},{cy}) — rejecting", flush=True)
                                else:
                                    found = True
                                    print(f"[executor] VISION FOUND ({cx}, {cy}) '{vmatch.get('label', target_name)}'", flush=True)
                                    self.memory.log_event("vision_fallback_hit", {
                                        "app_name": app_name,
                                        "element_label": target_name,
                                        "x": cx, "y": cy,
                                    })
                    if not found:
                        print(f"[executor] '{target_name}' NOT FOUND", flush=True)

        if self.cancelled:
            return result

        # STEP 2: Speak the instruction (blocking — user hears before cursor moves)
        # The intro line in app.py already announced whichever step we started on;
        # don't repeat that one. Every subsequent step gets a "Next, ..." preface.
        if step_index != self.intro_spoken_index:
            self.voice.speak_and_wait(f"Next, {step_text}")

        if self.cancelled:
            return result

        # STEP 3: Move cursor AFTER speaking
        if found:
            self.overlay.animate_to(cx, cy, step_text)
            result.update({"success": True, "element_found": True, "coordinates": {"x": cx, "y": cy}})
            self.memory.log_event("element_found", {
                "app_name": app_name, "element_label": target_name,
                "x": cx, "y": cy,
            })
        elif not target_name:
            self.overlay.show_step(step_text, 300, 200)
            result["success"] = True
        else:
            self.memory.log_event("element_not_found", {
                "app_name": app_name, "element_label": target_name,
            })

        return result
