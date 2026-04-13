"""
Halo — AI Cursor Guide (Multi-Agent Architecture)

Agents:
  1. Planner   — generates steps from voice command (agents/planner.py)
  2. Executor  — finds UI elements, moves cursor (agents/executor.py)
  3. Critic    — validates each step pass/fail (agents/critic.py)
  4. Memory    — learns positions, caches tasks (memory.py)
  5. Search    — expert fallback for unknown apps (agents/search.py)

Control loop: Parse → Planner → loop(Executor → Critic) → Memory.distill()

Run: python -u app.py
"""

import sys
import os
import ctypes
import threading
import time

# Fix COM threading before any other imports
if sys.platform == "win32":
    try:
        ctypes.windll.ole32.CoInitializeEx(0, 0)
    except OSError:
        pass

from overlay import HaloOverlay
from voice_input import VoiceInputManager
from voice_output import VoiceOutputManager
from app_detector import get_active_window
from backend_client import BackendClient
from ui_elements import get_ui_elements, find_element_by_name
from browser_bridge import start_bridge, get_browser_elements
from memory import MemoryStore
from agents.planner import PlannerAgent
from agents.executor import ExecutorAgent
from agents.critic import CriticAgent
from agents.search import SearchAgent
from step_watcher import StepWatcher, shutdown_hook
from recorder import RoutineRecorder
from video_learner import VideoLearner

# ── Globals ───────────────────────────────────────────────────────────

overlay: HaloOverlay = None
voice_input: VoiceInputManager = None
voice_output: VoiceOutputManager = None
backend: BackendClient = None

# Agents
planner: PlannerAgent = None
executor: ExecutorAgent = None
critic_agent: CriticAgent = None
search_agent: SearchAgent = None
memory: MemoryStore = None

# Session state
current_steps = []
current_targets = []
current_step_index = 0
current_app_name = ""
current_task = ""
session_active = False
guidance_running = False
session_results = []
pending_queries = []  # Queue of commands to run after current guidance finishes
STEP_DELAY = 6.0  # Fallback delay for steps without a target element
NARRATION_DELAY = 3.0  # Narration-only steps (no target) use short fixed gap
GATE_TIMEOUT = 45.0  # Max seconds to wait for user to act on a step
MAX_RETRIES = 1  # Only 1 retry — fast fail, don't waste time

# Recording state
recorder: "RoutineRecorder | None" = None
step_watcher: "StepWatcher | None" = None
recording_name = ""  # Name of the routine currently being recorded

# Video learning state
video_learner: "VideoLearner | None" = None
video_learning_thread: "threading.Thread | None" = None

# Pending routine-save state — set when a duplicate is detected and we're
# waiting for the user to either say "use existing" or give a new name.
pending_routine_save: "dict | None" = None

# ── App detection ─────────────────────────────────────────────────────

KNOWN_APPS = {
    "vs code": "Visual Studio Code", "vscode": "Visual Studio Code",
    "visual studio code": "Visual Studio Code", "chrome": "Chrome",
    "google chrome": "Chrome", "brave": "Brave", "firefox": "Firefox",
    "edge": "Edge", "word": "Word", "excel": "Excel",
    "powerpoint": "PowerPoint", "notepad": "Notepad", "explorer": "Explorer",
    "spotify": "Spotify", "discord": "Discord", "slack": "Slack",
    "teams": "Teams", "davinci": "DaVinci Resolve", "resolve": "DaVinci Resolve",
    "photoshop": "Photoshop", "premiere": "Premiere Pro", "blender": "Blender",
    "after effects": "After Effects", "fl studio": "FL Studio",
    "ableton": "Ableton", "obs": "OBS Studio", "figma": "Figma",
    "youtube": "Brave",
}


def detect_app(text: str) -> str:
    """Detect which app to guide. Priority:
    1. App name mentioned in voice command
    2. Whatever app is currently on screen (foreground)
    """
    text_lower = text.lower()

    # 1. User said an app name explicitly
    for keyword, app_name in KNOWN_APPS.items():
        if keyword in text_lower:
            return app_name

    # 2. Whatever is in the foreground — get the process name directly.
    import ctypes
    import ctypes.wintypes
    import os

    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32

    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return "Unknown"

    # Get the PID of the foreground window
    pid = ctypes.wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))

    # Open the process and read its executable name
    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    h_proc = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
    exe_name = ""
    if h_proc:
        try:
            buf = ctypes.create_unicode_buffer(1024)
            size = ctypes.wintypes.DWORD(1024)
            if kernel32.QueryFullProcessImageNameW(h_proc, 0, buf, ctypes.byref(size)):
                exe_name = os.path.basename(buf.value)
        finally:
            kernel32.CloseHandle(h_proc)

    # Map common executable names to friendly app names
    exe_lower = exe_name.lower()
    exe_map = {
        "code.exe": "Visual Studio Code",
        "cursor.exe": "Cursor",
        "brave.exe": "Brave",
        "chrome.exe": "Chrome",
        "firefox.exe": "Firefox",
        "msedge.exe": "Edge",
        "winword.exe": "Word",
        "excel.exe": "Excel",
        "powerpnt.exe": "PowerPoint",
        "photoshop.exe": "Photoshop",
        "illustrator.exe": "Illustrator",
        "premiere.exe": "Premiere Pro",
        "afterfx.exe": "After Effects",
        "blender.exe": "Blender",
        "figma.exe": "Figma",
        "resolve.exe": "DaVinci Resolve",
        "obs64.exe": "OBS Studio",
        "discord.exe": "Discord",
        "slack.exe": "Slack",
        "spotify.exe": "Spotify",
        "notion.exe": "Notion",
        "explorer.exe": "File Explorer",
    }
    if exe_lower in exe_map:
        return exe_map[exe_lower]

    # Fallback: window title
    length = user32.GetWindowTextLengthW(hwnd)
    if length > 0:
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        title = buf.value
        if title.strip():
            parts = title.rsplit(" - ", 1)
            return parts[-1].strip() if len(parts) > 1 else title.strip()

    # Last resort: strip .exe
    return exe_name[:-4] if exe_lower.endswith(".exe") else (exe_name or "Unknown")


def get_all_elements(app_name: str) -> list[dict]:
    ui = get_ui_elements(app_name=app_name)
    browser = get_browser_elements()
    if browser:
        print(f"[halo] +{len(browser)} browser elements", flush=True)
    return ui + browser


# ══════════════════════════════════════════════════════════════════════
#  CONTROL LOOP — orchestrates all 5 agents
# ══════════════════════════════════════════════════════════════════════

def process_command(transcript: str):
    """
    Control loop flow:
      1. Parse intent via backend
      2. GUIDE  → Planner → loop(Executor → Critic) → Memory
      3. NAVIGATE → single Executor → Critic
      4. STOP/NEXT/RETRY → direct handlers
    """
    global current_steps, current_step_index, current_targets
    global current_app_name, current_task, session_active, session_results, guidance_running

    # ── Step 1: Detect app & parse intent ─────────────────────────────
    current_app_name = detect_app(transcript)
    print(f"[halo] App: {current_app_name}", flush=True)

    parsed = backend.parse_command(transcript, current_app_name)
    intent = parsed.get("intent", "navigate")
    target = parsed.get("target", "")
    print(f"[halo] Intent: {intent}, Target: {target}", flush=True)

    # The LLM made sense of this transcript → Whisper heard it correctly.
    # Feed the words into learned vocabulary so future transcriptions get
    # biased toward them. Runs in memory lock, no latency impact.
    if intent != "navigate" or target:
        memory.learn_vocabulary(transcript)

    # ── Step 2: Direct handlers (no agent calls) ─────────────────────
    if intent == "stop":
        # PROTECT long-running video learning from false-positive stops.
        # The LLM sometimes classifies noise ("ouch", "beep") as stop.
        # If video learning is running, require an unambiguous stop phrase
        # with an actual stop word. Otherwise ignore and log.
        learning_active = (
            video_learner is not None
            and video_learning_thread is not None
            and video_learning_thread.is_alive()
        )
        if learning_active:
            clean_for_stop = transcript.lower().strip()
            has_explicit_stop = bool(re.search(
                r"\b(stop|cancel|quit|abort|nevermind|never mind|forget it|"
                r"enough|shut up|not this|drop it|halt|wait stop)\b",
                clean_for_stop,
            ))
            if not has_explicit_stop:
                print(f"[halo] ignored weak stop during learning: {transcript!r}", flush=True)
                return
        stop_session()  # Stops task, keeps session alive
        return
    if intent == "shutdown":
        shutdown_session()  # Full goodbye, needs "Halo" again
        return
    if intent == "next":
        advance_step()
        return
    if intent == "retry":
        run_step_with_critic(current_step_index)
        return
    if intent == "describe":
        return

    # ── Routines: record / stop recording / replay ──────────────────
    if intent == "record":
        start_recording(target or f"{current_app_name} routine")
        return
    if intent == "record_stop":
        finish_recording()
        return
    if intent == "replay":
        run_routine(target)
        return
    if intent == "watch_video":
        start_video_learning(target or f"{current_app_name} tutorial")
        return

    # ── Step 3: GUIDE — full Planner → Executor → Critic pipeline ────
    if intent == "guide":
        current_task = target
        session_results = []

        # Check cached template FIRST — skip UI scan + API entirely
        cached_template = memory.get_task_template(current_app_name, target)
        if cached_template and cached_template.get("success_rate", 0) > 0.8:
            print(f"[halo] Using cache — instant!", flush=True)
            plan = planner.plan(current_app_name, target, [])
            current_steps = plan.get("steps", [])
            current_targets = plan.get("target_elements", [])
            if current_steps:
                first_step = current_steps[0]
                voice_output.speak_and_wait(f"Okay, to {target}. First, {first_step}.")
                guidance_running = True
                executor.intro_spoken_index = 0
                run_step_with_critic(0)
                return

        # No cache — scan UI + call API
        print(f"[halo] Scanning '{current_app_name}'...", flush=True)

        # Run UI scan and API call in PARALLEL
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=2) as pool:
            ui_future = pool.submit(get_all_elements, current_app_name)
            # Start API call with empty names, update after scan finishes
            ui_elems = ui_future.result()

        ui_names = [e["label"] for e in ui_elems[:100]]
        print(f"[halo] {len(ui_elems)} elements", flush=True)

        if len(ui_elems) == 0:
            voice_output.speak(f"I can't find {current_app_name}. Make sure it's open.")
            return

        # ── Agent 1: Planner ──────────────────────────────────────────
        plan = planner.plan(current_app_name, target, ui_names)
        current_steps = plan.get("steps", [])
        current_targets = plan.get("target_elements", [])
        source = plan.get("source", "api")

        # ── Agent 5: Search (fallback if Planner returned < 2 steps) ─
        if len(current_steps) < 2:
            print(f"[halo] Planner returned {len(current_steps)} steps, trying Search agent...", flush=True)
            search_result = search_agent.search(current_app_name, target, ui_names)
            if len(search_result.get("steps", [])) > len(current_steps):
                current_steps = search_result["steps"]
                current_targets = search_result["target_elements"]
                source = "search"

        if not current_steps:
            voice_output.speak("I couldn't figure out the steps for that.")
            return

        # Skip leading steps that are already satisfied. If step N+1's target
        # is already visible in the current UI scan, step N (usually "click
        # Insert tab" or similar) is a no-op — the user is already there.
        # Pure-local check on data we already have → zero added latency.
        skip_to = 0
        current_ui_labels = {e.get("label", "") for e in ui_elems}
        while skip_to < len(current_steps) - 1:
            next_target = current_targets[skip_to + 1] if skip_to + 1 < len(current_targets) else ""
            if next_target and next_target in current_ui_labels:
                print(f"[halo] Step {skip_to + 1} already satisfied "
                      f"('{next_target}' visible) — skipping", flush=True)
                skip_to += 1
            else:
                break

        current_step_index = skip_to
        print(f"[halo] {len(current_steps)} steps (source: {source}):", flush=True)
        for i, s in enumerate(current_steps):
            t = current_targets[i] if i < len(current_targets) else "?"
            marker = "·" if i < skip_to else " "
            print(f"  {marker}[{i+1}] {s} -> '{t}'", flush=True)

        guidance_running = True
        # Tell user what we're about to do, then start
        first_step = current_steps[skip_to] if skip_to < len(current_steps) else current_steps[0]
        voice_output.speak_and_wait(f"Okay, to {target}. First, {first_step}.")
        executor.intro_spoken_index = skip_to

        # ── Loop: Executor → Critic per step ──────────────────────────
        run_step_with_critic(skip_to)
        return

    # ── Step 4: NAVIGATE — single Executor → Critic ──────────────────
    if intent == "navigate":
        print(f"[halo] Navigate: '{target}'", flush=True)
        elements = get_all_elements(current_app_name)
        print(f"[halo] {len(elements)} elements", flush=True)
        matched = find_element_by_name(target, elements)

        if matched:
            cx, cy = matched["x"], matched["y"]
            print(f"[halo] Found at ({cx}, {cy})", flush=True)
            overlay.animate_to(cx, cy, matched.get("label", target))
            voice_output.speak(f"Here's {matched['label']}.")
            memory.log_event("element_found", {
                "app_name": current_app_name, "element_label": target, "x": cx, "y": cy
            })
        else:
            # Browser: point to address bar
            is_browser = current_app_name.lower() in ["brave", "chrome", "edge", "firefox"]
            if is_browser:
                addr = find_element_by_name("Address and search bar", elements)
                if not addr:
                    addr = find_element_by_name("address", elements)
                if addr:
                    overlay.animate_to(addr["x"], addr["y"], f"Type {target} here")
                    voice_output.speak(f"Click the address bar and type {target}.")
                else:
                    voice_output.speak(f"Press Ctrl+L and type {target}.")
            else:
                voice_output.speak(f"I couldn't find {target}.")


# ══════════════════════════════════════════════════════════════════════
#  ROUTINES — record & replay user-defined workflows
# ══════════════════════════════════════════════════════════════════════

def start_recording(name: str):
    """Begin recording a new routine. Clicks are captured until 'stop recording'."""
    global recorder, recording_name
    if recorder and recorder.is_recording():
        voice_output.speak_and_wait("I'm already recording. Say 'stop recording' first.")
        return
    recording_name = name.strip() or f"{current_app_name} routine"
    app_name = current_app_name or "Unknown"

    # Announce FIRST and wait — user must know recording is live before clicking,
    # otherwise the first few clicks happen while TTS is still speaking and feel
    # like they were ignored.
    voice_output.speak_and_wait(
        f"Okay, recording {recording_name}. Start clicking now. Say stop recording when you're done."
    )

    get_elems = lambda: get_all_elements(app_name)
    recorder = RoutineRecorder(get_elements_fn=get_elems)
    recorder.start(app_name)
    # Raise mic energy threshold — ambient audio shouldn't register as user speech
    VoiceInputManager.exclusive_mode_active = True
    print(f"[halo] Recording '{recording_name}' in {app_name} (mic: exclusive)", flush=True)


def finish_recording():
    """Stop recording and save the routine to memory."""
    global recorder, recording_name
    if not recorder or not recorder.is_recording():
        voice_output.speak("I'm not recording anything right now.")
        return
    steps = recorder.stop()
    app_name = current_app_name or "Unknown"
    # Drop mic threshold back to normal
    VoiceInputManager.exclusive_mode_active = False
    if not steps:
        voice_output.speak(f"No clicks captured. Routine {recording_name} not saved.")
    else:
        # Conflict-check against ALL existing routines (recordings + tutorials)
        if save_routine_with_conflict_check(recording_name, app_name, steps):
            voice_output.speak(
                f"Saved {recording_name} with {len(steps)} steps. "
                f"You can now say 'do my {recording_name}' to replay it."
            )
        # If False, save_routine_with_conflict_check already spoke and pending_routine_save is set
    recorder = None
    recording_name = ""


def _async_exclusive_stop_check(transcript: str, context: str, on_stop) -> None:
    """Run an LLM-based stop check in the background without blocking the
    voice loop. If the LLM says 'stop', invoke on_stop() on the calling
    thread's behalf. Otherwise drop the utterance silently.

    context is a short label ('recording', 'video_learning') that the LLM
    uses to phrase its decision.
    on_stop: zero-arg callable to invoke if stop is detected.
    """
    def _worker(text=transcript, ctx=context, handler=on_stop):
        try:
            result = backend.classify_stop(text, ctx)
        except Exception as e:
            print(f"[halo] classify_stop failed ({ctx}): {e}", flush=True)
            return
        action = (result or {}).get("action", "ignore")
        if action == "stop":
            print(f"[halo] LLM stop detected ({ctx}): {text!r}", flush=True)
            try:
                handler()
            except Exception as e:
                print(f"[halo] exclusive stop handler failed: {e}", flush=True)
        else:
            print(f"[halo] ignored ({ctx}): {text!r}", flush=True)

    threading.Thread(target=_worker, daemon=True).start()


def save_routine_with_conflict_check(name: str, app_name: str, steps: list) -> bool:
    """Save a routine, but if an identical step sequence already exists under
    a different name, defer the save and ask the user how to resolve.

    Returns True if saved immediately, False if deferred (waiting on user).
    """
    global pending_routine_save
    name = (name or "").strip()
    existing = memory.find_duplicate_routine(steps)
    if existing and existing.get("name", "").lower() != name.lower():
        existing_display = existing.get("display_name") or existing.get("name", "")
        pending_routine_save = {
            "steps": steps,
            "app_name": app_name,
            "original_name": name,
            "existing_name": existing_display,
        }
        voice_output.speak_and_wait(
            f"You already have a routine called {existing_display} with these exact steps. "
            f"Say 'use existing' to keep it, or say a new name like 'save as my export flow'."
        )
        print(f"[halo] Duplicate routine detected: '{name}' matches existing '{existing_display}'", flush=True)
        return False
    memory.save_routine(name, app_name, steps)
    return True


def _try_resolve_pending_routine_save(transcript: str) -> bool:
    """If we're waiting for a name conflict resolution, try to resolve
    the user's utterance against it. Returns True if handled (caller should
    return immediately from on_command)."""
    global pending_routine_save
    if not pending_routine_save:
        return False

    clean = transcript.strip().lower().rstrip(".?!").strip()
    pending = pending_routine_save

    # "Use existing" / "keep it" / "use the old one" → don't save the new one
    use_existing_phrases = (
        "use existing", "use the existing", "keep it", "keep the existing",
        "use that one", "use the old", "use old", "yes use", "okay use",
        "alright use", "use it",
    )
    if any(p in clean for p in use_existing_phrases):
        existing = pending["existing_name"]
        voice_output.speak(f"Okay, keeping {existing}. Nothing new saved.")
        print(f"[halo] Pending routine resolved: kept existing '{existing}'", flush=True)
        pending_routine_save = None
        return True

    # "Cancel" / "never mind" → drop the save entirely
    cancel_phrases = ("cancel", "never mind", "nevermind", "forget it", "drop it")
    if any(p in clean for p in cancel_phrases):
        voice_output.speak("Okay, cancelled. Nothing saved.")
        pending_routine_save = None
        return True

    # "Save as X" / "call it X" / "name it X" → save under new name
    import re
    rename_re = re.compile(
        r"(?:save (?:it )?as|call it|name it|rename to|use the name)\s+(?:my\s+)?(.+)",
        re.IGNORECASE,
    )
    m = rename_re.search(clean)
    if m:
        new_name = m.group(1).strip().rstrip(".?!").strip()
        # Trim trailing "routine" / "workflow" since save_routine normalizes anyway
        new_name = re.sub(r"\s+(routine|workflow)$", "", new_name, flags=re.IGNORECASE).strip()
        if new_name:
            memory.save_routine(new_name, pending["app_name"], pending["steps"])
            n_steps = len(pending["steps"])
            voice_output.speak(
                f"Okay, saved as {new_name} with {n_steps} steps. "
                f"You can now say 'do my {new_name}' to replay it."
            )
            print(f"[halo] Pending routine saved under new name: '{new_name}'", flush=True)
            pending_routine_save = None
            return True

    # If the user just spoke a short bare name (1-4 words, no command words),
    # treat that as the new name.
    if 1 <= len(clean.split()) <= 4 and not any(
        word in clean for word in ("halo", "stop", "next", "skip", "do", "run", "play", "watch", "record")
    ):
        new_name = clean.strip()
        if new_name:
            memory.save_routine(new_name, pending["app_name"], pending["steps"])
            n_steps = len(pending["steps"])
            voice_output.speak(
                f"Okay, saved as {new_name} with {n_steps} steps. "
                f"You can now say 'do my {new_name}' to replay it."
            )
            print(f"[halo] Pending routine saved (bare name): '{new_name}'", flush=True)
            pending_routine_save = None
            return True

    # Local regex didn't match — fall through to LLM classification.
    # Runs in background so it doesn't block the voice loop.
    def _llm_resolve(text=transcript, p=pending):
        global pending_routine_save
        try:
            result = backend.resolve_conflict(
                text, p["existing_name"], p["original_name"] or "untitled"
            )
        except Exception as e:
            print(f"[halo] resolve_conflict LLM call failed: {e}", flush=True)
            voice_output.speak(
                "Sorry, I didn't catch that. Say 'use existing' or pick a new name."
            )
            return

        action = (result or {}).get("action", "unclear")
        print(f"[halo] LLM conflict resolution: {action} ({result})", flush=True)

        if action == "keep":
            existing = p["existing_name"]
            voice_output.speak(f"Okay, keeping {existing}. Nothing new saved.")
            pending_routine_save = None
        elif action == "rename":
            new_name = (result.get("new_name") or "").strip()
            if not new_name:
                voice_output.speak(
                    "I caught that you want a new name but I didn't hear what. Try again."
                )
                return
            memory.save_routine(new_name, p["app_name"], p["steps"])
            n_steps = len(p["steps"])
            voice_output.speak(
                f"Okay, saved as {new_name} with {n_steps} steps. "
                f"You can now say 'do my {new_name}' to replay it."
            )
            print(f"[halo] LLM resolved: saved as '{new_name}'", flush=True)
            pending_routine_save = None
        elif action == "cancel":
            voice_output.speak("Okay, cancelled. Nothing saved.")
            pending_routine_save = None
        else:  # unclear
            voice_output.speak(
                "I didn't catch that. Say 'use existing' to keep the old one, "
                "or say 'save as' followed by a new name."
            )

    threading.Thread(target=_llm_resolve, daemon=True).start()
    return True  # still consumed — user is in the resolution loop


def start_video_learning(routine_name: str):
    """Kick off background video-learning for a tutorial. URL comes from clipboard."""
    global video_learner, video_learning_thread
    if video_learner is None:
        voice_output.speak("Video learning isn't available.")
        return
    if video_learning_thread and video_learning_thread.is_alive():
        voice_output.speak("I'm already learning from a video. Wait for it to finish or say stop.")
        return

    # Pre-flight: check that clipboard actually contains a valid URL or
    # a real local video file path BEFORE spawning the learning thread.
    # Prevents kicking off a doomed learn against terminal logs or random
    # clipboard garbage that happens to contain "http".
    from video_learner import _get_clipboard_text, _looks_like_url, _looks_like_local_file
    clip = _get_clipboard_text()
    if not (_looks_like_url(clip) or _looks_like_local_file(clip)):
        voice_output.speak(
            "I don't see a video link on your clipboard. Copy a YouTube link "
            "or a video file path first, then ask me again."
        )
        print(f"[halo] start_video_learning aborted — clipboard invalid ({len(clip)} chars)", flush=True)
        return

    app_for_routine = current_app_name or "Unknown"
    video_learner.reset()

    def _wrapped():
        import traceback
        # Raise mic energy threshold so speaker-to-mic feedback from the
        # downloaded tutorial video doesn't register as user commands.
        VoiceInputManager.exclusive_mode_active = True
        try:
            video_learner.learn_from_source(routine_name, app_for_routine, "")
        except SystemExit as e:
            print(f"[learner] BLOCKED SystemExit({e.code}) — something tried to kill the process", flush=True)
            try:
                voice_output.speak("Something went wrong learning that video.")
            except Exception:
                pass
        except BaseException as e:
            print(f"[learner] CRASH: {type(e).__name__}: {e}", flush=True)
            traceback.print_exc()
            try:
                voice_output.speak(f"Sorry, learning failed. Check the terminal.")
            except Exception:
                pass
        finally:
            VoiceInputManager.exclusive_mode_active = False

    video_learning_thread = threading.Thread(target=_wrapped, daemon=True)
    video_learning_thread.start()
    print(f"[halo] Video learning started for '{routine_name}' in {app_for_routine} (mic: exclusive)", flush=True)


def _bring_app_to_foreground(app_name: str) -> bool:
    """Find the target app's window and bring it to the foreground via Win32.
    Returns True if found+activated, False otherwise."""
    if not app_name:
        return False
    try:
        from ui_elements import find_window_by_app
        hwnd = find_window_by_app(app_name)
    except Exception:
        hwnd = None
    if not hwnd:
        # Fall back: warn the user
        voice_output.speak(
            f"I can't find {app_name} open. Please open it first."
        )
        print(f"[halo] _bring_app_to_foreground: '{app_name}' window not found", flush=True)
        return False
    try:
        import ctypes
        user32 = ctypes.windll.user32
        SW_SHOW = 5
        SW_RESTORE = 9
        user32.ShowWindow(hwnd, SW_RESTORE)
        user32.SetForegroundWindow(hwnd)
        user32.BringWindowToTop(hwnd)
        time.sleep(0.4)  # let the window settle before scanning
        print(f"[halo] Brought '{app_name}' (hwnd={hwnd}) to foreground", flush=True)
        return True
    except Exception as e:
        print(f"[halo] _bring_app_to_foreground failed: {e}", flush=True)
        return False


def run_routine(name: str):
    """Replay a saved routine, feeding its steps through the existing gated loop."""
    global current_steps, current_targets, current_step_index, current_task
    global current_app_name, session_results, guidance_running

    routine = memory.get_routine(name)
    if not routine:
        known = memory.list_routines()
        if known:
            voice_output.speak(
                f"I don't have a routine called {name}. I know: {', '.join(known[:3])}."
            )
        else:
            voice_output.speak(
                f"I don't have a routine called {name}. Say record my {name} to teach me."
            )
        return

    # Rehydrate steps into the format run_step_with_critic expects
    routine_steps = routine.get("steps", [])
    if not routine_steps:
        voice_output.speak(f"Routine {name} is empty.")
        return

    target_app = routine.get("app_name") or current_app_name
    current_app_name = target_app
    current_task = f"routine: {routine.get('display_name', name)}"

    # Bring the target app to the foreground so the cursor moves in the right window
    _bring_app_to_foreground(target_app)
    def _step_text(s: dict) -> str:
        label = s.get("label", "")
        if label.startswith("point ("):
            return "Click here"
        return f"Click {label}" if label else "Click here"

    current_steps = [_step_text(s) for s in routine_steps]
    current_targets = [s.get("label", "") for s in routine_steps]
    current_step_index = 0
    session_results = []

    memory.mark_routine_replayed(name)
    print(f"[halo] Replaying routine '{name}' — {len(current_steps)} steps", flush=True)
    voice_output.speak_and_wait(
        f"Running {routine.get('display_name', name)}. First, {current_steps[0]}."
    )
    guidance_running = True
    executor.intro_spoken_index = 0
    run_step_with_critic(0)


# ══════════════════════════════════════════════════════════════════════
#  STEP EXECUTION — Executor → Critic with retry
# ══════════════════════════════════════════════════════════════════════

def run_step_with_critic(step_idx: int):
    """Run Agent 2 (Executor) → Agent 3 (Critic) for one step. Retry on fail."""
    global current_step_index
    current_step_index = step_idx

    if not guidance_running or step_idx >= len(current_steps):
        if step_idx >= len(current_steps) and guidance_running:
            finish_session(success=True)
        return

    step_text = current_steps[step_idx]
    target_name = current_targets[step_idx] if step_idx < len(current_targets) else ""

    print(f"[halo] Step {step_idx + 1}/{len(current_steps)}: {step_text}", flush=True)

    # Get fresh elements for this step
    all_elements = get_all_elements(current_app_name)

    # ── Agent 2: Executor ───────────────────────────────────────────
    if not guidance_running:
        return

    exec_result = executor.execute(
        step_idx, step_text, target_name, current_app_name, all_elements
    )

    if not guidance_running:
        return

    # ── Agent 3: Critic ───────────────────────────────────────────
    critic_result = critic_agent.validate(exec_result)

    if critic_result["pass"]:
        session_results.append({"step": step_idx, "pass": True})
        if guidance_running:
            # Pre-snapshot the UI so the watcher can detect "new elements appeared"
            pre_snap = step_watcher.snapshot(all_elements) if step_watcher else set()
            coords = exec_result.get("coordinates", {})
            target_xy = (coords.get("x", 0), coords.get("y", 0))

            # If the matched UI label is a long descriptive string (e.g. a label
            # that sits next to the actual clickable control), the user's click
            # is going to land near the control, not the label text. Use a wider
            # click-radius for these cases.
            matched_label = exec_result.get("matched_label", "") or ""
            if len(matched_label) > 25:
                gating_radius = 250
                print(f"[halo] long label ({len(matched_label)} chars) — wider gating radius {gating_radius}", flush=True)
            else:
                gating_radius = None  # use watcher's default

            def _gated_next(idx=step_idx, tname=target_name, txy=target_xy,
                             snap=pre_snap, radius=gating_radius):
                # Narration-only step → short fixed delay, nothing to gate on
                if not tname or not txy or txy == (0, 0):
                    time.sleep(NARRATION_DELAY)
                    if guidance_running:
                        run_step_with_critic(idx + 1)
                    return

                # Action-gated: wait until we see the user did it
                if step_watcher and step_watcher.wait_for_step_complete(
                    tname, txy, snap, timeout=GATE_TIMEOUT, click_radius=radius
                ):
                    if guidance_running:
                        time.sleep(0.4)
                        run_step_with_critic(idx + 1)
                else:
                    if guidance_running:
                        voice_output.speak("Take your time. Say skip if you want to move on.")
                        if step_watcher and step_watcher.wait_for_step_complete(
                            tname, txy, snap, timeout=GATE_TIMEOUT, click_radius=radius
                        ):
                            if guidance_running:
                                time.sleep(0.4)
                                run_step_with_critic(idx + 1)

            threading.Thread(target=_gated_next, daemon=True).start()
        return

    # Element not found — wait for user to click previous step, then retry
    print(f"[halo] '{target_name}' not found — waiting for you to click...", flush=True)
    voice_output.speak(f"Click the highlighted element first. Then I'll find {target_name}.")

    for _ in range(25):  # 5 seconds for user to click, check stop every 200ms
        if not guidance_running:
            return
        time.sleep(0.2)

    if not guidance_running:
        return

    # Retry with fresh scan
    all_elements = get_all_elements(current_app_name)
    exec_result = executor.execute(step_idx, step_text, target_name, current_app_name, all_elements)

    if not guidance_running:
        return

    if critic_agent.validate(exec_result)["pass"]:
        session_results.append({"step": step_idx, "pass": True})
    else:
        # Failed — tell user clearly
        print(f"[halo] '{target_name}' still not found.", flush=True)
        overlay.show_step(f"Couldn't find {target_name} — try clicking it manually", 300, 200)
        voice_output.speak(f"I couldn't find {target_name}. Please try clicking it manually.")
        session_results.append({"step": step_idx, "pass": False})
        memory.log_event("step_failed", {
            "app_name": current_app_name,
            "element_label": target_name,
            "reason": "not visible after retry",
        })

    if guidance_running:
        threading.Timer(STEP_DELAY, lambda idx=step_idx: run_step_with_critic(idx + 1)).start()


# ══════════════════════════════════════════════════════════════════════
#  SESSION MANAGEMENT
# ══════════════════════════════════════════════════════════════════════

def finish_session(success: bool):
    global guidance_running
    guidance_running = False
    overlay.hide_cursor()
    voice_output.speak("All done!")
    memory.log_event("task_complete", {
        "app_name": current_app_name, "task": current_task,
        "steps": [{"instruction": s, "target_element": current_targets[i] if i < len(current_targets) else ""}
                  for i, s in enumerate(current_steps)],
        "success": success,
    })
    # ── Agent 4: Memory distillation (background, zero API calls) ─────
    memory.distill_session()
    passed = sum(1 for r in session_results if r.get("pass"))
    print(f"[halo] Session: {passed}/{len(session_results)} steps passed", flush=True)

    # Process queued commands
    if pending_queries:
        next_cmd = pending_queries.pop(0)
        print(f"[halo] Processing queued: '{next_cmd}'", flush=True)
        voice_output.speak_and_wait("Now handling your next request.")
        threading.Thread(target=process_command, args=(next_cmd,), daemon=True).start()


def stop_session():
    """Stop current guidance but keep session alive — user can give new commands."""
    global current_steps, current_step_index, guidance_running, recorder
    guidance_running = False
    executor.cancel()
    # Detect if a video-learning thread is mid-flight so we can give the
    # user a clearer message about what's actually happening.
    learning_in_progress = (
        video_learner is not None
        and video_learning_thread is not None
        and video_learning_thread.is_alive()
    )
    recording_in_progress = recorder is not None and recorder.is_recording()
    if video_learner:
        video_learner.cancel()
    # If a recording is in flight, stop it cleanly (saves whatever was captured)
    if recording_in_progress:
        try:
            finish_recording()
        except Exception as e:
            print(f"[halo] finish_recording during stop failed: {e}", flush=True)
    voice_output.stop()  # Kill TTS mid-speech
    current_steps = []
    current_step_index = 0
    overlay.hide_cursor()
    memory.distill_session()
    if learning_in_progress:
        voice_output.speak(
            "Okay, cancelling the tutorial. I'll wrap up in the background — "
            "nothing will be saved."
        )
        print("[halo] Video learning cancellation requested.", flush=True)
    elif recording_in_progress:
        # finish_recording already spoke
        print("[halo] Recording stopped via stop_session.", flush=True)
    else:
        voice_output.speak("Okay, stopped. What else do you need?")
    print("[halo] Guidance stopped. Session still active.", flush=True)


def shutdown_session():
    """Fully shut down — requires 'Halo' again to restart."""
    global session_active, guidance_running, current_steps, current_step_index
    guidance_running = False
    session_active = False
    voice_input.session_active = False
    executor.cancel()
    if video_learner:
        video_learner.cancel()
    voice_output.stop()
    current_steps = []
    current_step_index = 0
    overlay.hide_cursor()
    memory.distill_session()
    voice_output.speak("Goodbye! Say Halo when you need me again.")
    print("[halo] Session fully closed.", flush=True)


def advance_step():
    global current_step_index
    current_step_index += 1
    if current_step_index >= len(current_steps):
        finish_session(success=True)
        return
    run_step_with_critic(current_step_index)


def on_command(transcript: str):
    global session_active, guidance_running, current_steps, current_step_index
    clean = transcript.strip().lower().rstrip(".").strip()

    # ── PENDING ROUTINE-SAVE CONFLICT — check first ────────────────────
    # If we just told the user "you already have a routine called X",
    # interpret their next utterance as a resolution to that conflict.
    if pending_routine_save and _try_resolve_pending_routine_save(transcript):
        return

    import re

    # ── INTERJECTION / NOISE FILTER ────────────────────────────────────
    # Whisper hallucinates short interjections and onomatopoeia
    # ("ouch", "oh", "hmm", "uh", "beep beep", "ahem") from chair creaks,
    # lip smacks, breath, and ambient noise. Drop these before they hit
    # any intent path.
    NOISE_WORDS = {
        "ouch", "ow", "oof", "oh", "huh", "uh", "uhh", "uhhh", "um", "umm",
        "hmm", "hmmm", "mhm", "mmh", "mm", "tsk", "psst", "shh", "aw", "aww",
        "eh", "ehh", "ah", "ahh", "ha", "haha", "hehe", "yeah", "yep", "nope",
        "nah", "okay", "ok", "alright", "hey", "hi", "hello", "yo", "uhhuh",
        "beep", "boop", "bop", "ding", "dong", "ahem", "whoops", "oops",
        "wow", "whoa", "woah", "bruh", "bro", "dude",
    }
    # Tokenize into alphabetic words (ignore punctuation/commas)
    words = re.findall(r"[a-zA-Z']+", clean)
    # If EVERY word is a noise word, drop the whole utterance
    if words and all(w.lower() in NOISE_WORDS for w in words):
        print(f"[halo] dropped noise-only utterance: {transcript!r}", flush=True)
        return
    # If MOST words (>=70%) are noise AND total length is short, also drop
    if words and len(words) <= 4:
        noise_count = sum(1 for w in words if w.lower() in NOISE_WORDS)
        if noise_count / len(words) >= 0.7:
            print(f"[halo] dropped mostly-noise short utterance: {transcript!r}", flush=True)
            return

    # ── URGENT INTENTS: check BEFORE any filtering ─────────────────────
    # Stop recording, shutdown, and stop must work even for tiny/garbled
    # transcriptions ("top recording", "shut down", "stop", "bye").

    # Match stop-recording with fuzzy partial: handles whisper dropping letters
    # ("top recording", "stop record", "stop rec", "done recording", etc.)
    stop_recording_re = re.compile(
        r"\b(s?top|stop|done|end|finish|save)\b.*\b(rec|record|recording)\b"
        r"|\b(that'?s it|save it|done)\b",
        re.IGNORECASE,
    )
    shutdown_re = re.compile(
        r"\b(shut ?down|shutdown|goodbye|good ?bye|bye bye|see ya|see you|"
        r"that'?s all|i'?m done|done for (today|now)|sign off|signing off)\b",
        re.IGNORECASE,
    )

    # ── EXCLUSIVE MODE: recording ──────────────────────────────────────
    # During recording, only stop/shutdown commands are processed. Everything
    # else is either the user demonstrating OR noise. Stop detection is
    # fast-regex first, LLM-aware fallback for weird phrasings.
    if recorder and recorder.is_recording():
        bare_stop_re = re.compile(
            r"\b(stop|cancel|quit|enough|stop it|stop this|stop the recording|"
            r"that'?s enough|i'?m done|finish it|wrap it up|cut it|"
            r"nevermind|never mind|forget it|drop it|abort|halt)\b",
            re.IGNORECASE,
        )
        if stop_recording_re.search(clean) or bare_stop_re.search(clean):
            print(f"[halo] INSTANT stop-recording: '{transcript}'", flush=True)
            finish_recording()
            return
        if shutdown_re.search(clean):
            print(f"[halo] INSTANT shutdown during recording: '{transcript}'", flush=True)
            finish_recording()  # save what we have first
            shutdown_session()
            return
        # LLM-aware fallback — wake word present but regex missed
        _async_exclusive_stop_check(transcript, "recording",
                                    on_stop=lambda: (finish_recording(), None)[1])
        return

    # ── EXCLUSIVE MODE: video learning ─────────────────────────────────
    # During video download/transcribe/vision, ONLY stop/shutdown commands
    # are processed. Everything else is silently ignored to protect the
    # long-running async task from noise/video-audio/environmental commands.
    learning_in_progress = (
        video_learner is not None
        and video_learning_thread is not None
        and video_learning_thread.is_alive()
    )
    if learning_in_progress:
        instant_stop_re = re.compile(
            r"\b(stop|cancel|quit|abort|halt|enough|"
            r"nevermind|never mind|forget it|forget that|drop it|scratch that|"
            r"wait stop|hold on stop|stop it|stop this|stop learning|stop watching)\b",
            re.IGNORECASE,
        )
        if instant_stop_re.search(clean):
            print(f"[halo] INSTANT stop-learning: '{transcript}'", flush=True)
            stop_session()
            return
        if shutdown_re.search(clean):
            print(f"[halo] INSTANT shutdown during learning: '{transcript}'", flush=True)
            shutdown_session()
            return
        # LLM-aware fallback — wake word present but regex missed
        _async_exclusive_stop_check(transcript, "video_learning",
                                    on_stop=lambda: (stop_session(), None)[1])
        return

    # ── INSTANT REPLAY MATCH ──────────────────────────────────────────
    # If the utterance starts with "do my X" / "run my X" / "play my X"
    # and X fuzzy-matches a saved routine, trigger replay immediately
    # without waiting for the LLM. The LLM is unreliable for replay parsing
    # because routine names are often weird (whisper mishears them).
    replay_re = re.compile(
        r"\b(?:do|run|play|start|execute|launch)\s+(?:my\s+)?(.+?)(?:\s+routine|\s+workflow|\?|\.|$)",
        re.IGNORECASE,
    )
    rm = replay_re.search(clean)
    if rm and not guidance_running and (not recorder or not recorder.is_recording()):
        candidate = rm.group(1).strip().rstrip(".,?!")
        if candidate and len(candidate) >= 2:
            try:
                routine = memory.get_routine(candidate)
            except Exception:
                routine = None
            if routine:
                print(f"[halo] INSTANT replay match: '{candidate}' -> {routine.get('name')}", flush=True)
                # Set up app context like process_command would
                global current_app_name
                current_app_name = detect_app(transcript)
                if not session_active:
                    globals()["session_active"] = True
                threading.Thread(target=run_routine, args=(candidate,), daemon=True).start()
                return

    # Shutdown should ALWAYS work even if guidance is running
    if shutdown_re.search(clean):
        print(f"[halo] INSTANT shutdown: '{transcript}'", flush=True)
        shutdown_session()
        return

    # ── Junk / hallucination / TTS-echo filtering ──────────────────────
    junk = ["thank you", "thanks", "thank you very much", "okay", "let's see",
            "hmm", "uh", "um", "you", "bye", "yeah", "yes", "no", "oh", "what",
            "goodbye", "see you", "alright", "sure", "cool", "got it", "nice",
            "bye bye", "that's it", "all done", "okay stopping", "moving on",
            "i'll guide you", "please click", "still can't find", "step 1",
            "step 2", "step 3", "step 4", "step 5", "click insert", "click table"]
    if len(clean) < 8 or clean in junk or clean.startswith("thank") or clean.startswith("step "):
        return

    # Filter out common phantom transcriptions (Whisper hallucinations when no real speech)
    hallucinations = ["thanks for watching", "subscribe", "like and subscribe",
                      "please subscribe", "see you next time", "voice commands for",
                      "ai cursor guide", "publish", "bye for now",
                      "thanks for listening", "don't forget to"]
    if any(h in clean for h in hallucinations):
        return

    # Filter TTS echo
    tts_echo_words = ["i'll guide", "i'll do that", "please click", "can't find",
                       "moving on", "all done", "skipping", "highlighted element",
                       "what else do you need", "okay stopped"]
    if any(w in clean for w in tts_echo_words):
        return

    print(f"[halo] Command: {transcript}", flush=True)

    # If guidance is running — FAST local check first, then LLM
    if guidance_running:
        # INSTANT stop check — no API call needed
        stop_signals = ["stop", "cancel", "quit", "enough", "shut up", "not this"]
        skip_signals = ["skip", "next", "move on"]

        if any(s in clean for s in stop_signals):
            print("[halo] INSTANT stop.", flush=True)
            stop_session()
            return

        if any(s in clean for s in skip_signals):
            print("[halo] INSTANT skip.", flush=True)
            advance_step()
            return

        # Fast local check: strong replace signals bypass the LLM entirely.
        # These phrases are unambiguous — user is correcting or changing plans.
        replace_signals = [
            "wait", "actually", "instead", "i meant", "never mind",
            "forget that", "cancel that", "no no", "not this", "rather than",
            "change of plans", "scratch that", "hold on", "hang on",
            "don't add", "don't do", "stop doing",
        ]
        if any(sig in clean for sig in replace_signals):
            print(f"[halo] INSTANT replace (strong signal) — '{transcript}'", flush=True)
            stop_session()
            time.sleep(0.3)
            threading.Thread(target=process_command, args=(transcript,), daemon=True).start()
            return

        # Otherwise → ask LLM whether it REPLACES or QUEUES.
        # Runs in background so it never blocks the main voice thread.
        def _classify_and_route(text=transcript):
            parsed = backend.parse_command(
                text, current_app_name,
                guidance_active=True, current_task=current_task,
            )
            relation = parsed.get("relation", "queue")
            print(f"[halo] Mid-guidance relation: {relation} for '{text}'", flush=True)
            if relation == "replace":
                stop_session()
                time.sleep(0.3)
                threading.Thread(target=process_command, args=(text,), daemon=True).start()
            else:
                pending_queries.append(text)
                print(f"[halo] Queued: '{text}'", flush=True)
                voice_output.speak("Got it, I'll do that next.")

        threading.Thread(target=_classify_and_route, daemon=True).start()
        return

    if not session_active:
        session_active = True
        print("[halo] Session started.", flush=True)
    threading.Thread(target=process_command, args=(transcript,), daemon=True).start()


# ══════════════════════════════════════════════════════════════════════
#  SMART WHISPER PROMPT — static core + per-call app/routines/learned
# ══════════════════════════════════════════════════════════════════════

# ~20 tokens — command words Whisper consistently mishears ("top" → "stop", etc.)
_STATIC_WHISPER_VOCAB = [
    "halo", "stop", "shutdown", "record", "recording", "replay",
    "routine", "skip", "next", "retry", "insert", "click", "figma",
    "that's it", "never mind",
]

# Hard cap — well under Whisper's 224-token initial_prompt limit
_WHISPER_PROMPT_MAX_WORDS = 45


def build_whisper_prompt() -> str:
    """Build a smart word-list prompt for Whisper biasing.

    Layers:
      1. Static command vocabulary (never changes)
      2. Current foreground app name (free from detect_app flow)
      3. Top 5 user routine names (learned)
      4. Top 15 most-used words from past successful commands (learned)

    Returns a comma-separated word list — NEVER a sentence — so Whisper
    uses it as vocabulary bias rather than conversation context to continue.
    """
    words: list[str] = list(_STATIC_WHISPER_VOCAB)

    # Current app — try foreground detection without a transcript
    try:
        current = current_app_name or _detect_foreground_app_name()
        if current:
            # Split multi-word app names so each token gets biased
            for part in current.split():
                if part and part.lower() not in (w.lower() for w in words):
                    words.append(part)
    except Exception:
        pass

    # Routines the user has recorded
    try:
        if memory:
            for rname in memory.list_routines()[:5]:
                for part in rname.split():
                    if part and part.lower() not in (w.lower() for w in words):
                        words.append(part)
    except Exception:
        pass

    # Learned vocabulary from successful past commands
    try:
        if memory:
            for w in memory.get_vocabulary_hint(top_n=15):
                if w.lower() not in (x.lower() for x in words):
                    words.append(w)
    except Exception:
        pass

    # Hard cap — drop trailing learned words first if we overflow
    if len(words) > _WHISPER_PROMPT_MAX_WORDS:
        words = words[:_WHISPER_PROMPT_MAX_WORDS]

    return ", ".join(words)


def _detect_foreground_app_name() -> str:
    """Lightweight version of detect_app that only looks at foreground.
    Used for Whisper prompt when there's no transcript yet."""
    try:
        import ctypes
        import ctypes.wintypes
        import os
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        hwnd = user32.GetForegroundWindow()
        if not hwnd:
            return ""
        pid = ctypes.wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        h_proc = kernel32.OpenProcess(0x1000, False, pid.value)
        if not h_proc:
            return ""
        try:
            buf = ctypes.create_unicode_buffer(1024)
            size = ctypes.wintypes.DWORD(1024)
            if kernel32.QueryFullProcessImageNameW(h_proc, 0, buf, ctypes.byref(size)):
                return os.path.basename(buf.value).replace(".exe", "")
        finally:
            kernel32.CloseHandle(h_proc)
    except Exception:
        pass
    return ""


# ══════════════════════════════════════════════════════════════════════
#  MAIN — Initialize all agents and start
# ══════════════════════════════════════════════════════════════════════

def main():
    global overlay, voice_input, voice_output, backend
    global planner, executor, critic_agent, search_agent, memory, step_watcher
    global video_learner

    _boot = time.time()
    print("[halo] Starting Halo...", flush=True)

    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        pass
    sw = ctypes.windll.user32.GetSystemMetrics(0)
    sh = ctypes.windll.user32.GetSystemMetrics(1)

    # Init everything fast — no blocking
    backend = BackendClient()
    memory = MemoryStore()
    voice_output = VoiceOutputManager()
    start_bridge()

    planner = PlannerAgent(backend=backend, memory=memory)
    critic_agent = CriticAgent(screen_width=sw, screen_height=sh)
    search_agent = SearchAgent(backend=backend)

    overlay = HaloOverlay()
    overlay.start()

    executor = ExecutorAgent(
        overlay=overlay, voice=voice_output, memory=memory, backend=backend
    )

    # Step watcher shares a lambda that re-scans elements for whichever app is current
    step_watcher = StepWatcher(
        get_elements_fn=lambda: get_all_elements(current_app_name),
        is_running_fn=lambda: guidance_running,
    )

    voice_input = VoiceInputManager(
        on_command=on_command,
        prompt_provider=build_whisper_prompt,
    )
    voice_input.start()

    video_learner = VideoLearner(
        voice_input=voice_input,
        voice_output=voice_output,
        backend=backend,
        memory=memory,
        save_callback=save_routine_with_conflict_check,
    )

    print(f"[halo] Ready in {time.time()-_boot:.1f}s. Say 'Halo'.", flush=True)

    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        print("\n[halo] Shutting down...", flush=True)
        voice_input.stop()
        memory.distill_session()
        shutdown_hook()
        if overlay:
            overlay.quit()


if __name__ == "__main__":
    os.environ["HF_HUB_DISABLE_SYMLINKS_WARNING"] = "1"
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        pass
    main()
