"""
Ruby — AI Cursor Guide (Multi-Agent Architecture)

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
import re
import ctypes
import threading
import time

# Fix COM threading before any other imports
if sys.platform == "win32":
    try:
        ctypes.windll.ole32.CoInitializeEx(0, 0)
    except OSError:
        pass

from overlay import RubyOverlay
from voice_input import VoiceInputManager
from voice_output import VoiceOutputManager
from app_detector import get_active_window
from backend_client import BackendClient
from ui_elements import get_ui_elements, find_element_by_name
from browser_bridge import start_bridge, get_browser_elements, get_active_browser_page
from memory import MemoryStore
from agents.planner import PlannerAgent
from agents.executor import ExecutorAgent
from agents.critic import CriticAgent
from agents.search import SearchAgent
from step_watcher import StepWatcher, shutdown_hook
from recorder import RoutineRecorder
from video_learner import VideoLearner

# ── Globals ───────────────────────────────────────────────────────────

overlay: RubyOverlay = None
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
current_recorded_coords: list[tuple | None] = []  # Per-step (x,y) fallback from recorder, parallel to current_targets
current_vision_descriptions: list[str] = []  # Per-step rich visual description from /api/describe-elements (browsers only)
current_step_index = 0
current_app_name = ""
current_task = ""
current_routine_name = ""  # Set during replay; empty for normal guide flow
current_routine_is_video = False  # True when replaying a video-learned routine (→ strict match)
session_active = False
guidance_running = False
session_results = []
pending_queries = []  # Queue of commands to run after current guidance finishes
_web_fallback_used_this_session = False  # Only allow one Tavily fallback per guide session
_routine_heal_used_this_session = False  # Only allow one heal attempt per replay session
pending_rename_routine = ""  # Set when Ruby asks "is this name good?" — next utterance resolves it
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


BROWSER_CHROME_KEYWORDS = (
    "tab", "bookmark", "history", "downloads", "extension",
    "address bar", "back button", "forward button", "reload",
    "incognito", "private window", "new window", "close tab",
    "open tab", "switch tab", "zoom in", "zoom out",
    "brave shields", "brave rewards", "brave wallet",
)

BROWSER_APPS = {"Brave", "Chrome", "Firefox", "Edge"}


# Labels almost never the right click target. Status badges, version
# strings, generic CTAs that appear many places. The planner LLM was
# picking these because they're short and sound action-y.
_GARBAGE_LABELS = {
    "go", "get", "now", "new", "free", "pro", "beta", "alpha", "trial",
    "active", "online", "offline", "loading", "ready", "done",
    "click here", "learn more", "see more", "show more", "view all",
    "·", ".", "...", "…", "—", "-",
}

# Element types that are pure decoration — never a real click target.
# Keep CONTAINERS/Groups in the list (they often have meaningful labels)
# but drop pure visual elements.
_DECORATION_TYPES = {"Image", "ImageControl", "Separator", "SeparatorControl",
                     "Thumb", "ThumbControl"}


def _looks_like_junk_label(label: str) -> bool:
    """True if the label is something the planner should NEVER pick as a
    click target: window titles, URLs, email addresses, long sentences,
    timestamps, etc."""
    l = label.strip()
    if not l:
        return True
    low = l.lower()
    # Window titles ("ChatGPT - Brave", "Document1 - Word")
    if " - brave" in low or " - chrome" in low or " - firefox" in low or " - edge" in low:
        return True
    if low.endswith(" - word") or low.endswith(" - excel") or low.endswith(" - powerpoint"):
        return True
    # URLs / domains
    if low.startswith("http://") or low.startswith("https://") or low.startswith("www."):
        return True
    if low.endswith(".com") or low.endswith(".org") or low.endswith(".net") or low.endswith(".io"):
        return True
    # Email-like
    if "@" in l and "." in l.split("@", 1)[-1]:
        return True
    # Overlong "paragraph" labels (tooltips, narration, content)
    if len(l) > 60:
        return True
    # Pure timestamps / numbers
    stripped = l.replace(":", "").replace(".", "").replace(",", "").replace(" ", "").replace("-", "")
    if stripped.isdigit() and len(stripped) >= 4:
        return True
    # Prompt-injection patterns from vision hallucination
    if "->" in l or l.startswith("[") or l.startswith("{"):
        return True
    return False


def _curate_planner_labels(elements: list[dict]) -> list[str]:
    """Filter the UI element list down to labels that are useful for the
    planner LLM. Drop garbage (status badges, decorations, single chars,
    duplicates, window titles, URLs) so the LLM picks real action targets.
    Returns up to 100 unique cleaned labels, with clickable controls first."""
    seen: set[str] = set()
    clickable: list[str] = []
    other: list[str] = []
    for e in elements:
        label = (e.get("label") or "").strip()
        if not label:
            continue
        el_type = (e.get("type") or "").strip()
        if el_type in _DECORATION_TYPES:
            continue
        # Drop window titles, URLs, emails, long paragraphs, timestamps
        if _looks_like_junk_label(label):
            continue
        # Drop garbage one-word chrome labels (case-insensitive)
        norm = label.lower().strip(" .·…-—")
        if norm in _GARBAGE_LABELS:
            continue
        if len(norm) <= 1:
            continue
        if label in seen:
            continue
        seen.add(label)
        # Prioritize clickable controls — they go first in the list the
        # planner sees, so the LLM is biased toward picking real buttons.
        role = (e.get("role") or "").lower()
        tag = (e.get("tag") or "").lower()
        is_clickable = (
            el_type in _CLICKABLE_TYPES_HINT
            or any(k in el_type for k in ("Button", "Menu", "Tab", "Link", "Item"))
            or role in ("button", "link", "tab", "menuitem", "option", "checkbox",
                         "radio", "combobox", "listitem")
            or tag in ("a", "button", "input", "select", "textarea", "summary")
        )
        if is_clickable:
            clickable.append(label)
        else:
            other.append(label)
    # Clickables first, then other — up to 100 total
    merged = clickable + other
    return merged[:100]


# Desktop UIA clickable hint (duplicate of ui_elements.py list — kept here
# so this module doesn't have to import from ui_elements, which imports
# pywinauto and takes time on first touch).
_CLICKABLE_TYPES_HINT = {
    "Button", "ButtonControl", "SplitButton", "SplitButtonControl",
    "MenuItem", "MenuItemControl", "TabItem", "TabItemControl",
    "Hyperlink", "HyperlinkControl", "CheckBox", "CheckBoxControl",
    "RadioButton", "RadioButtonControl", "ListItem", "ListItemControl",
    "TreeItem", "TreeItemControl", "ToolBar", "ToolBarControl",
}


def _batch_describe_browser_steps(steps: list, url: str, page_title: str) -> list:
    """For a browser guide plan, look up or fetch rich visual descriptions
    for each step. Returns a list the same length as `steps` — each entry
    is either the cached/fresh description, or empty string on failure.

    Flow:
      1. Check vision_cache for each step — cached entries skip vision entirely
      2. If ANY step is missing a description, take ONE screenshot and batch
         all missing descriptions into a single /api/describe-elements call
      3. Populate cache with fresh descriptions for next time
    """
    try:
        from vision_cache import vision_cache
        from screen_capture import grab_screen_b64
    except Exception as e:
        print(f"[ruby] hybrid: import failed: {e}", flush=True)
        return [""] * len(steps)

    descriptions: list = [""] * len(steps)
    missing_idxs: list = []
    missing_steps: list = []
    for i, step in enumerate(steps):
        cached = vision_cache.get(url, step)
        if cached:
            descriptions[i] = cached
        else:
            missing_idxs.append(i)
            missing_steps.append(step)

    cache_hits = len(steps) - len(missing_idxs)
    if cache_hits:
        print(f"[ruby] hybrid: {cache_hits}/{len(steps)} cached, {len(missing_idxs)} missing", flush=True)
    else:
        print(f"[ruby] hybrid: 0/{len(steps)} cached — fetching all via vision", flush=True)

    if not missing_steps:
        return descriptions

    # Take ONE screenshot for all missing steps
    try:
        shot = grab_screen_b64()
    except Exception as e:
        print(f"[ruby] hybrid: screenshot failed: {e}", flush=True)
        return descriptions

    if not shot:
        return descriptions

    # Batch-describe — groq's llama-4-scout returns all descriptions in one call
    try:
        app_hint = (page_title or "").split(" - ")[0][:40] or "web app"
        result = backend.describe_elements(shot, missing_steps[:8], app_name=app_hint)
        fresh = result.get("descriptions", []) or []
        for j, idx in enumerate(missing_idxs[:8]):
            if j < len(fresh) and fresh[j]:
                descriptions[idx] = fresh[j]
                vision_cache.set(url, steps[idx], fresh[j])
        print(f"[ruby] hybrid: vision returned {sum(1 for d in fresh if d)}/{len(missing_steps)} descriptions", flush=True)
    except Exception as e:
        print(f"[ruby] hybrid: describe-elements failed: {e}", flush=True)

    return descriptions


def _hide_cursor_after_click_or_timeout(target_xy: tuple, timeout_sec: float = 20.0):
    """Navigate path helper — after pointing the cursor at an element,
    wait for the user to click (anywhere near the target) OR a timeout,
    then hide the cursor overlay. Keeps the screen clean after one-shot
    navigate commands."""
    try:
        from step_watcher import _get_shared_hook
        hook = _get_shared_hook()
        hook.last_click_xy = None
        tx, ty = target_xy
        start = time.time()
        while (time.time() - start) < timeout_sec:
            click = hook.last_click_xy
            if click:
                cx, cy = click
                # Any click within 120px of target → they acted, hide cursor
                if abs(cx - tx) <= 120 and abs(cy - ty) <= 120:
                    break
                # Click anywhere else → also hide (user moved on)
                break
            time.sleep(0.1)
    except Exception as e:
        print(f"[ruby] navigate hide-wait error: {e}", flush=True)
    try:
        if overlay is not None:
            overlay.hide_cursor()
    except Exception:
        pass


def _get_browser_window_title() -> str:
    """Return the raw foreground window title (used when the Ruby browser
    extension can't report the page — blocked sites, extension disabled,
    incognito without extension access, etc.)."""
    try:
        hwnd = ctypes.windll.user32.GetForegroundWindow()
        if not hwnd:
            return ""
        length = ctypes.windll.user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return ""
        buf = ctypes.create_unicode_buffer(length + 1)
        ctypes.windll.user32.GetWindowTextW(hwnd, buf, length + 1)
        return (buf.value or "").strip()
    except Exception:
        return ""


# Sites where browsers intentionally block extensions from reading page
# content. Ruby can't see into these — instead of blindly planning against
# the browser chrome, give honest, useful guidance for each.
#
# Each entry: (keyword_in_title_or_task, friendly response, short overlay text)
_BLOCKED_SITES = [
    {
        "site": "Chrome Web Store",
        "title_keywords": ("chrome web store", "developer dashboard", "chromewebstore"),
        "task_keywords": ("publish extension", "post extension", "submit extension",
                           "upload extension", "google extension"),
        "response": (
            "I can't see inside the Chrome Web Store — Google blocks extensions "
            "from reading that page, including mine. To publish your extension, "
            "sign in at chromewebstore.google.com/devconsole, pay the one-time "
            "five-dollar developer fee if it's your first time, click New Item, "
            "upload a zip of your extension folder, fill in the store listing, "
            "and submit for review."
        ),
        "short": "Chrome Web Store blocks extensions — guiding you verbally",
    },
    {
        "site": "Banking / Financial sites",
        "title_keywords": ("paypal", "chase", "bank of america", "wells fargo",
                           "citibank", "hsbc", "barclays", "santander"),
        "task_keywords": ("transfer money", "pay bill", "check balance"),
        "response": (
            "I can't see inside banking pages — they block extensions for "
            "security. You'll need to navigate that yourself. I'd rather you "
            "confirm every click on financial sites anyway."
        ),
        "short": "Banking sites block extensions",
    },
    {
        "site": "Government / sensitive",
        "title_keywords": ("gov.in", ".gov", "passport", "aadhaar", "irs.gov"),
        "task_keywords": ("file tax", "passport application"),
        "response": (
            "Government sites usually block extensions. I can't see this page, "
            "so please navigate it yourself. I can describe the general flow "
            "if you tell me what you're trying to do."
        ),
        "short": "Government sites block extensions",
    },
]


def _check_blocked_site(window_title: str, task: str) -> "dict | None":
    """Return a blocked-site handler if the current browser page matches one,
    or None. Matches on either the window title OR the user's task phrasing."""
    title_lower = (window_title or "").lower()
    task_lower = (task or "").lower()
    for entry in _BLOCKED_SITES:
        # Match if ANY title keyword appears, OR any task keyword appears
        if any(k in title_lower for k in entry["title_keywords"]):
            return entry
        if any(k in task_lower for k in entry["task_keywords"]):
            # Task-based match — also confirm we're probably on that site
            # (avoid false positives for "can you help me publish extension"
            # when the user isn't actually on the store yet).
            # Soft match: if ANY word from title_keywords is in title, confirm.
            if any(k.split()[0] in title_lower for k in entry["title_keywords"]):
                return entry
    return None


def _page_name_from_title_url(title: str, url: str) -> str:
    """Turn a page title + URL into a clean app-name.

    Examples:
      ('(12) Feed | LinkedIn', 'https://www.linkedin.com/feed') -> 'LinkedIn'
      ('GitHub - ruby', 'https://github.com/foo/ruby') -> 'GitHub'
      ('Figma - my design', 'https://figma.com/file/abc') -> 'Figma'
    """
    if not (title or url):
        return ""

    # Prefer domain-based detection — it's more reliable than parsing titles
    import re as _re
    host = ""
    try:
        m = _re.search(r"https?://([^/]+)", url or "")
        if m:
            host = m.group(1).lower()
            # Strip www. and common subdomains for cleaner naming
            host = _re.sub(r"^(www|m|app|web)\.", "", host)
    except Exception:
        pass

    domain_map = {
        "linkedin.com": "LinkedIn",
        "github.com": "GitHub",
        "gitlab.com": "GitLab",
        "figma.com": "Figma",
        "docs.google.com": "Google Docs",
        "sheets.google.com": "Google Sheets",
        "slides.google.com": "Google Slides",
        "drive.google.com": "Google Drive",
        "mail.google.com": "Gmail",
        "calendar.google.com": "Google Calendar",
        "youtube.com": "YouTube",
        "twitter.com": "Twitter",
        "x.com": "X",
        "reddit.com": "Reddit",
        "stackoverflow.com": "Stack Overflow",
        "notion.so": "Notion",
        "notion.site": "Notion",
        "canva.com": "Canva",
        "slack.com": "Slack",
        "discord.com": "Discord",
        "whatsapp.com": "WhatsApp",
        "web.whatsapp.com": "WhatsApp",
        "messenger.com": "Messenger",
        "openai.com": "OpenAI",
        "chat.openai.com": "ChatGPT",
        "chatgpt.com": "ChatGPT",
        "claude.ai": "Claude",
        "anthropic.com": "Anthropic",
        "airtable.com": "Airtable",
        "trello.com": "Trello",
        "asana.com": "Asana",
        "linear.app": "Linear",
        "jira.com": "Jira",
        "atlassian.net": "Jira",
        "confluence.com": "Confluence",
    }
    for domain, name in domain_map.items():
        if domain in host:
            return name

    # Title-based fallback — strip common patterns
    if title:
        t = title.strip()
        # Strip leading notification counts like "(12) "
        t = _re.sub(r"^\(\d+\)\s*", "", t)
        # Try splitting on " | " or " - " and taking the last piece
        # (usually the app/site name)
        for sep in (" | ", " — ", " - "):
            if sep in t:
                parts = [p.strip() for p in t.split(sep) if p.strip()]
                if parts:
                    # Prefer the shortest non-empty piece (usually the brand)
                    return min(parts, key=len)
        return t[:40]

    # Host-only fallback — just the top-level name without TLD
    if host:
        parts = host.split(".")
        if len(parts) >= 2:
            return parts[-2].capitalize()

    return ""


def _wants_browser_chrome(text_lower: str) -> bool:
    """True if the user's phrasing is clearly about the browser itself
    (tabs, bookmarks, reload, etc.) rather than the page content."""
    return any(kw in text_lower for kw in BROWSER_CHROME_KEYWORDS)


def detect_app(text: str) -> str:
    """Detect which app to guide. Priority:
    1. App name mentioned in voice command (word-boundary match, not substring)
    2. If foreground is a browser AND extension reports a page AND the
       command is NOT about browser chrome → use the page name
    3. Whatever app is currently on screen (foreground)
    """
    import re as _re
    text_lower = text.lower()

    # 1. User said an app name explicitly — match as WHOLE WORDS.
    # Substring matching used to catch "obs" inside "jobs", "word" inside
    # any sentence about words, "edge" inside "edge case", etc. Word-boundary
    # regex prevents those false positives.
    for keyword, app_name in KNOWN_APPS.items():
        # Escape the keyword for regex, wrap in \b boundaries
        pattern = r"\b" + _re.escape(keyword) + r"\b"
        if _re.search(pattern, text_lower):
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
        foreground_app = exe_map[exe_lower]
        # 2b. If foreground is a browser AND the user's command isn't about
        # browser chrome, return the actual PAGE name from the extension.
        if foreground_app in BROWSER_APPS and not _wants_browser_chrome(text_lower):
            try:
                page = get_active_browser_page()
            except Exception:
                page = None
            if page:
                page_name = _page_name_from_title_url(
                    page.get("title", ""), page.get("url", "")
                )
                if page_name:
                    print(f"[ruby] browser page: {foreground_app} -> {page_name}", flush=True)
                    return page_name
        return foreground_app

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
        print(f"[ruby] +{len(browser)} browser elements", flush=True)
    return ui + browser


# ══════════════════════════════════════════════════════════════════════
#  CONTROL LOOP — orchestrates all 5 agents
# ══════════════════════════════════════════════════════════════════════

def process_command(transcript: str, forced_app: str = ""):
    """
    Control loop flow:
      1. Parse intent via backend
      2. GUIDE  → Planner → loop(Executor → Critic) → Memory
      3. NAVIGATE → single Executor → Critic
      4. STOP/NEXT/RETRY → direct handlers

    forced_app: when set (used by the queue processor), override the
    auto-detected app name with this value. Prevents queued commands
    from running against whatever window happens to be focused when
    they're eventually processed.
    """
    global current_steps, current_step_index, current_targets
    global current_app_name, current_task, session_active, session_results, guidance_running

    # ── Step 1: Detect app & parse intent ─────────────────────────────
    if forced_app:
        current_app_name = forced_app
        print(f"[ruby] App: {current_app_name} (from queue snapshot)", flush=True)
    else:
        current_app_name = detect_app(transcript)
        print(f"[ruby] App: {current_app_name}", flush=True)

    parsed = backend.parse_command(transcript, current_app_name)
    intent = parsed.get("intent", "navigate")
    target = parsed.get("target", "")
    print(f"[ruby] Intent: {intent}, Target: {target}", flush=True)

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
                print(f"[ruby] ignored weak stop during learning: {transcript!r}", flush=True)
                return
        stop_session()  # Stops task, keeps session alive
        return
    if intent == "shutdown":
        shutdown_session()  # Full goodbye, needs "Ruby" again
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
        global _web_fallback_used_this_session, current_routine_name, current_routine_is_video, current_recorded_coords
        current_task = target
        session_results = []
        globals()["_last_step_uia_count"] = 0  # reset nav-drop tracker per session
        globals()["_last_step_browser_url"] = ""  # reset URL-stability tracker
        _web_fallback_used_this_session = False
        current_routine_name = ""  # Clear — this is a guide, not a routine replay
        current_routine_is_video = False  # Guide flows always use loose matching

        # Empty target = parse-command couldn't extract a concrete task from
        # the transcript (noise/garbled speech). Bail gracefully instead of
        # running a hallucinated plan.
        if not target or not target.strip():
            print(f"[ruby] guide intent with empty target — transcript was unclear, dropping", flush=True)
            voice_output.speak("I didn't catch that. Can you say it again?")
            return

        # Check cached template FIRST — skip UI scan + API entirely
        cached_template = memory.get_task_template(current_app_name, target)
        if cached_template and cached_template.get("success_rate", 0) > 0.8:
            print(f"[ruby] Using cache — instant!", flush=True)
            plan = planner.plan(current_app_name, target, [])
            current_steps = plan.get("steps", [])
            current_targets = plan.get("target_elements", [])
            current_recorded_coords = []  # Guide flow has no recorded coords
            if current_steps:
                first_step = current_steps[0]
                voice_output.speak_and_wait(f"Okay, to {target}. First, {first_step}.")
                guidance_running = True
                executor.intro_spoken_index = 0
                run_step_with_critic(0)
                return

        # No cache — scan UI + call API
        print(f"[ruby] Scanning '{current_app_name}'...", flush=True)
        # Show loading pulse so user sees Ruby is working during the scan
        try:
            if overlay is not None:
                overlay.show_loading(f"Planning: {target[:40]}")
        except Exception:
            pass

        # Run UI scan and API call in PARALLEL
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=2) as pool:
            ui_future = pool.submit(get_all_elements, current_app_name)
            # Start API call with empty names, update after scan finishes
            ui_elems = ui_future.result()

        # Initial scan can be broken right after window focus — retry once if tiny
        desktop_apps_set = {"Word", "Excel", "PowerPoint", "Outlook", "Visual Studio Code", "Photoshop", "Figma", "Blender"}
        if (
            current_app_name in desktop_apps_set
            and len(ui_elems) < 30
            and not get_active_browser_page()  # don't double-wait for browser pages
        ):
            print(f"[ruby] initial scan looks broken ({len(ui_elems)} elements) — quick retry", flush=True)
            time.sleep(0.3)
            ui_elems = get_all_elements(current_app_name)

        # Build a curated list for the planner — drop garbage labels that
        # confuse the LLM. Keep clickable controls (Button/MenuItem/Tab/Link),
        # drop pure-static decorations and ambiguous one-word chrome labels.
        ui_names = _curate_planner_labels(ui_elems)
        print(f"[ruby] {len(ui_elems)} elements ({len(ui_names)} sent to planner)", flush=True)

        if len(ui_elems) == 0:
            voice_output.speak(f"I can't find {current_app_name}. Make sure it's open.")
            return

        # ── Agent 1: Planner — include browser URL + page title for context ──
        # If the foreground is a browser, the extension bridge has been
        # storing the current page's URL + title. Pass them so the LLM can
        # give page-specific steps (e.g., "on LinkedIn /feed, click Me to
        # open the dropdown" vs "on /settings, just click Privacy").
        browser_url = ""
        browser_title = ""
        try:
            page = get_active_browser_page()
            if page:
                browser_url = page.get("url", "")
                browser_title = page.get("title", "")
        except Exception:
            pass

        # Blocked-site detection — when we're in a browser but the extension
        # isn't reporting (stale/missing/blocked), read the window title to
        # figure out which site. Some sites (chromewebstore.google.com,
        # banking, gov) block extensions by design. Ruby can't see those —
        # so instead of blindly planning, give a honest helpful response.
        if current_app_name in BROWSER_APPS and not browser_url:
            win_title = _get_browser_window_title()
            blocked = _check_blocked_site(win_title, target)
            if blocked:
                print(f"[ruby] blocked-site hit: {blocked['site']}", flush=True)
                voice_output.speak(blocked["response"])
                overlay.show_step(blocked["short"], 300, 200)
                return

        plan = planner.plan(
            current_app_name, target, ui_names,
            current_url=browser_url, page_title=browser_title,
        )
        current_steps = plan.get("steps", [])
        current_targets = plan.get("target_elements", [])
        current_recorded_coords = []  # Guide flow has no recorded coords
        global current_vision_descriptions
        current_vision_descriptions = []
        source = plan.get("source", "api")

        # ── Agent 5: Search (fallback if Planner returned < 2 steps) ─
        if len(current_steps) < 2:
            print(f"[ruby] Planner returned {len(current_steps)} steps, trying Search agent...", flush=True)
            search_result = search_agent.search(current_app_name, target, ui_names)
            if len(search_result.get("steps", [])) > len(current_steps):
                current_steps = search_result["steps"]
                current_targets = search_result["target_elements"]
                source = "search"

        if not current_steps:
            voice_output.speak("I couldn't figure out the steps for that.")
            return

        # ── Browser: ALWAYS use Tavily docs for named web apps ────────
        # LinkedIn, Gmail, ChatGPT etc. have real multi-step flows that the
        # planner LLM hallucinates wrong (or short) versions of. Vision
        # can't fix a wrong plan — it can only find elements that exist
        # on screen right now. So for named web apps, ALWAYS fetch real
        # docs via Tavily and re-plan with them. Cached per (app, task)
        # so repeat runs are instant (0ms) — first run costs ~1.5-2s.
        is_browser_context_early = (
            current_app_name in BROWSER_APPS or bool(browser_url)
        )
        is_named_web_app = (
            is_browser_context_early and current_app_name not in BROWSER_APPS
        )
        if is_named_web_app:
            try:
                from plan_cache import plan_cache
                cached_plan = plan_cache.get(current_app_name, target)
                if cached_plan:
                    print(f"[ruby] plan cache HIT for '{current_app_name}' / '{target}'", flush=True)
                    current_steps = cached_plan["steps"]
                    current_targets = cached_plan["target_elements"]
                    source = "cache+web"
                else:
                    print(f"[ruby] named web app '{current_app_name}' — grounding plan via Tavily docs", flush=True)
                    upgraded = _try_web_fallback_replan(current_app_name, target, "")
                    # Accept the upgrade if it has at least as many steps
                    # (docs-grounded beats hallucinated even at same length)
                    if upgraded and upgraded.get("steps"):
                        up_steps = upgraded["steps"]
                        up_targets = upgraded["target_elements"]
                        # Only accept if upgrade is different from current plan
                        # (don't regress to identical hallucination)
                        if up_steps != current_steps:
                            current_steps = up_steps
                            current_targets = up_targets
                            plan_cache.set(current_app_name, target, current_steps, current_targets)
                            source = "api+web"
                            print(f"[ruby] plan grounded via docs: {len(current_steps)} steps", flush=True)
                        else:
                            print(f"[ruby] docs plan matches planner — keeping as-is", flush=True)
                    else:
                        print(f"[ruby] docs fetch returned nothing — using planner plan", flush=True)
            except Exception as e:
                print(f"[ruby] plan upgrade error: {e}", flush=True)

        # ── Browser hybrid: describe ONLY step 1 upfront ───────────────
        # Web apps need vision because DOM labels are unreliable, but
        # describing all steps from a SINGLE upfront screenshot is wrong —
        # steps 2+ happen after step 1's click opens a modal/menu, so the
        # initial screenshot doesn't even show those targets yet. Describe
        # step 1 now (visible in current screenshot), leave 2..N empty —
        # the executor will take a fresh screenshot at each step and
        # describe just that one (HYBRID LIVE REDO path in executor).
        is_browser_context = (
            current_app_name in BROWSER_APPS or bool(browser_url)
        )
        if is_browser_context and current_steps:
            current_vision_descriptions = _batch_describe_browser_steps(
                current_steps[:1],  # only step 1 from current screenshot
                browser_url, browser_title
            )
            # Pad with empty strings so list aligns to len(current_steps).
            # Empty = "describe live when this step runs".
            while len(current_vision_descriptions) < len(current_steps):
                current_vision_descriptions.append("")

        # Skip leading steps that are already satisfied. If step N+1's target
        # is already visible in the current UI scan, step N (usually "click
        # Insert tab" or similar) is a no-op — the user is already there.
        # Pure-local check on data we already have → zero added latency.
        skip_to = 0
        current_ui_labels = {e.get("label", "") for e in ui_elems}
        while skip_to < len(current_steps) - 1:
            next_target = current_targets[skip_to + 1] if skip_to + 1 < len(current_targets) else ""
            if next_target and next_target in current_ui_labels:
                print(f"[ruby] Step {skip_to + 1} already satisfied "
                      f"('{next_target}' visible) — skipping", flush=True)
                skip_to += 1
            else:
                break

        current_step_index = skip_to
        print(f"[ruby] {len(current_steps)} steps (source: {source}):", flush=True)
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
        print(f"[ruby] Navigate: '{target}'", flush=True)
        elements = get_all_elements(current_app_name)
        print(f"[ruby] {len(elements)} elements", flush=True)
        matched = find_element_by_name(target, elements)

        if matched:
            cx, cy = matched["x"], matched["y"]
            print(f"[ruby] Found at ({cx}, {cy})", flush=True)
            overlay.animate_to(cx, cy, matched.get("label", target))
            voice_output.speak(f"Here's {matched['label']}.")
            memory.log_event("element_found", {
                "app_name": current_app_name, "element_label": target, "x": cx, "y": cy
            })
            # Hide the cursor overlay after the user clicks (or after 20s).
            # Navigate is a one-shot "point here" — shouldn't linger forever.
            threading.Thread(
                target=_hide_cursor_after_click_or_timeout,
                args=((cx, cy), 20.0),
                daemon=True,
            ).start()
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
                    threading.Thread(
                        target=_hide_cursor_after_click_or_timeout,
                        args=((addr["x"], addr["y"]), 20.0),
                        daemon=True,
                    ).start()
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
    print(f"[ruby] Recording '{recording_name}' in {app_name} (mic: exclusive)", flush=True)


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
            # Refresh the GUI grid so the new card shows up immediately
            try:
                from gui.signals import get_bus
                get_bus().routines_changed.emit()
            except Exception:
                pass
            # Ask the user if the name is good — voice-first flow.
            # Ruby speaks the question; the next utterance is captured
            # by `pending_rename_routine` in on_command. Only if the user
            # actually says 'rename' / 'change' does the GUI dialog open.
            global pending_rename_routine
            pending_rename_routine = recording_name
            voice_output.speak(
                f"I saved {recording_name} with {len(steps)} steps. "
                f"Is that name good, or do you want to rename it?"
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
            print(f"[ruby] classify_stop failed ({ctx}): {e}", flush=True)
            return
        action = (result or {}).get("action", "ignore")
        if action == "stop":
            print(f"[ruby] LLM stop detected ({ctx}): {text!r}", flush=True)
            try:
                handler()
            except Exception as e:
                print(f"[ruby] exclusive stop handler failed: {e}", flush=True)
        else:
            print(f"[ruby] ignored ({ctx}): {text!r}", flush=True)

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
        print(f"[ruby] Duplicate routine detected: '{name}' matches existing '{existing_display}'", flush=True)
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
        print(f"[ruby] Pending routine resolved: kept existing '{existing}'", flush=True)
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
            print(f"[ruby] Pending routine saved under new name: '{new_name}'", flush=True)
            pending_routine_save = None
            return True

    # If the user just spoke a short bare name (1-4 words, no command words),
    # treat that as the new name.
    if 1 <= len(clean.split()) <= 4 and not any(
        word in clean for word in ("ruby", "stop", "next", "skip", "do", "run", "play", "watch", "record")
    ):
        new_name = clean.strip()
        if new_name:
            memory.save_routine(new_name, pending["app_name"], pending["steps"])
            n_steps = len(pending["steps"])
            voice_output.speak(
                f"Okay, saved as {new_name} with {n_steps} steps. "
                f"You can now say 'do my {new_name}' to replay it."
            )
            print(f"[ruby] Pending routine saved (bare name): '{new_name}'", flush=True)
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
            print(f"[ruby] resolve_conflict LLM call failed: {e}", flush=True)
            voice_output.speak(
                "Sorry, I didn't catch that. Say 'use existing' or pick a new name."
            )
            return

        action = (result or {}).get("action", "unclear")
        print(f"[ruby] LLM conflict resolution: {action} ({result})", flush=True)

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
            print(f"[ruby] LLM resolved: saved as '{new_name}'", flush=True)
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


def start_video_learning_with_url(routine_name: str, url: str):
    """Kick off video learning with an explicit URL (no clipboard read).
    Called by the GUI Learn tab when the user pastes a link directly."""
    global video_learner, video_learning_thread
    if video_learner is None:
        voice_output.speak("Video learning isn't available.")
        return
    if video_learning_thread and video_learning_thread.is_alive():
        voice_output.speak("I'm already learning from a video. Wait for it to finish or say stop.")
        return

    url = (url or "").strip()
    if not url:
        voice_output.speak("I need a video URL.")
        return

    from video_learner import _looks_like_url, _looks_like_local_file
    if not (_looks_like_url(url) or _looks_like_local_file(url)):
        voice_output.speak("That doesn't look like a valid video URL or file path.")
        print(f"[ruby] start_video_learning_with_url: invalid source '{url[:60]}'", flush=True)
        return

    app_for_routine = current_app_name or "Unknown"
    video_learner.reset()

    def _wrapped():
        import traceback
        VoiceInputManager.exclusive_mode_active = True
        try:
            video_learner.learn_from_source(routine_name, app_for_routine, url)
        except BaseException as e:
            print(f"[learner] CRASH: {type(e).__name__}: {e}", flush=True)
            traceback.print_exc()
            try:
                voice_output.speak("Sorry, learning failed.")
            except Exception:
                pass
        finally:
            VoiceInputManager.exclusive_mode_active = False

    video_learning_thread = threading.Thread(target=_wrapped, daemon=True)
    video_learning_thread.start()


def wipe_all_data():
    """Delete every local routine + knowledge-base entry AND every cloud routine
    for the signed-in user. Called by Settings > Account > Delete all my data.
    Does NOT sign the user out — that's a separate action."""
    global memory
    # Local wipe
    if memory is not None:
        try:
            with memory._lock:
                memory._kb = {
                    "apps": {},
                    "routines": {},
                    "learned_vocabulary": {},
                    "global_patterns": {},
                }
                memory._save()
            print("[ruby] wiped all local routines + learned data", flush=True)
        except Exception as e:
            print(f"[ruby] local wipe failed: {e}", flush=True)

    # Cloud wipe — delete each routine on the server
    sync = globals().get("sync_client")
    if sync is not None and sync._auth.is_signed_in:
        try:
            import requests
            resp = requests.get(
                f"{sync._backend}/api/routines/list",
                headers=sync._auth.auth_header(),
                timeout=15,
            )
            if resp.status_code == 200:
                for r in resp.json().get("routines", []):
                    name = r.get("name")
                    if name:
                        try:
                            requests.post(
                                f"{sync._backend}/api/routines/delete",
                                json={"name": name},
                                headers=sync._auth.auth_header(),
                                timeout=10,
                            )
                        except Exception:
                            pass
                print("[ruby] wiped cloud routines", flush=True)
        except Exception as e:
            print(f"[ruby] cloud wipe failed: {e}", flush=True)

    # Refresh the GUI grid
    try:
        from gui.signals import get_bus
        get_bus().routines_changed.emit()
    except Exception:
        pass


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
        print(f"[ruby] start_video_learning aborted — clipboard invalid ({len(clip)} chars)", flush=True)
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
    print(f"[ruby] Video learning started for '{routine_name}' in {app_for_routine} (mic: exclusive)", flush=True)


def _bring_app_to_foreground(app_name: str) -> bool:
    """Find the target app's window and bring it to the foreground.

    IMPORTANT: only restore if the window is ACTUALLY minimized. Calling
    ShowWindow(SW_RESTORE) on an already-maximized window unmaximizes it
    (shrinks it to windowed mode), which looks like "minimizing" from the
    user's perspective. We preserve the window's current size/state and
    just raise its Z-order when needed.
    """
    if not app_name:
        return False
    try:
        from ui_elements import find_window_by_app
        hwnd = find_window_by_app(app_name)
    except Exception:
        hwnd = None
    if not hwnd:
        voice_output.speak(
            f"I can't find {app_name} open. Please open it first."
        )
        print(f"[ruby] _bring_app_to_foreground: '{app_name}' window not found", flush=True)
        return False
    try:
        import ctypes
        user32 = ctypes.windll.user32

        # Check current window state — only restore if minimized
        # IsIconic returns non-zero if the window is minimized
        is_minimized = bool(user32.IsIconic(hwnd))
        current_foreground = user32.GetForegroundWindow()

        if is_minimized:
            # Only restore minimized windows — preserves maximized state
            SW_RESTORE = 9
            user32.ShowWindow(hwnd, SW_RESTORE)
            print(f"[ruby] Restored minimized '{app_name}'", flush=True)

        # Already focused? Skip the expensive SetForegroundWindow dance.
        if current_foreground == hwnd and not is_minimized:
            print(f"[ruby] '{app_name}' already foreground — no change needed", flush=True)
            return True

        # Activate — uses a small trick to bypass Windows' focus-stealing protection
        user32.SetForegroundWindow(hwnd)
        user32.BringWindowToTop(hwnd)

        # Short settle for the scan to see fresh UIA data
        time.sleep(0.3)
        print(f"[ruby] Brought '{app_name}' (hwnd={hwnd}) to foreground", flush=True)
        return True
    except Exception as e:
        print(f"[ruby] _bring_app_to_foreground failed: {e}", flush=True)
        return False


def run_routine(name: str):
    """Replay a saved routine, feeding its steps through the existing gated loop."""
    global current_steps, current_targets, current_step_index, current_task
    global current_app_name, current_routine_name, current_routine_is_video
    global session_results, guidance_running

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
    # Recorded (x,y) per step — used as fallback when UIA re-scan misses
    # the label on replay. The recorder captured what the user actually
    # clicked, so these coordinates are ground truth.
    global current_recorded_coords
    current_recorded_coords = []
    for s in routine_steps:
        if isinstance(s, dict):
            sx, sy = s.get("x", 0), s.get("y", 0)
            current_recorded_coords.append((sx, sy) if (sx or sy) else None)
        else:
            current_recorded_coords.append(None)
    current_step_index = 0
    current_routine_name = name
    # Detect video-learned routines by checking if any step has source="video".
    # Video routines use STRICT element matching (whole-word + LLM fallback)
    # because the narrator said specific words and we must not fuzzy-match.
    # Recorded routines use loose matching since the user's own click was
    # what defined the target.
    current_routine_is_video = any(
        (s.get("source") == "video") for s in routine_steps if isinstance(s, dict)
    )
    if current_routine_is_video:
        print(f"[ruby] routine '{name}' is video-learned → using STRICT element matching", flush=True)
    session_results = []
    globals()["_web_fallback_used_this_session"] = False
    globals()["_routine_heal_used_this_session"] = False

    memory.mark_routine_replayed(name)
    print(f"[ruby] Replaying routine '{name}' — {len(current_steps)} steps", flush=True)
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
    # Recorded fallback coords (only populated for replay of recorded routines)
    recorded_xy = None
    if step_idx < len(current_recorded_coords):
        recorded_xy = current_recorded_coords[step_idx]

    # Loading pulse for EVERY step transition — keeps the user informed
    # that Ruby is working between clicks. The orange pill pulses until
    # the executor's animate_to() clears it on element found.
    try:
        if overlay is not None:
            overlay.show_loading(f"Locating: {step_text[:40]}")
    except Exception:
        pass

    print(f"[ruby] Step {step_idx + 1}/{len(current_steps)}: {step_text}", flush=True)

    # Get fresh elements for this step. Desktop apps like Word/Excel often
    # return a tiny (~10-20 element) broken scan right after they regain
    # focus — the UI Automation tree isn't populated yet. If the first scan
    # looks suspiciously small, wait and retry. Threshold is 30 because
    # panes like File → Options legitimately have ~40-60 elements.
    all_elements = get_all_elements(current_app_name)
    desktop_apps = {"Word", "Excel", "PowerPoint", "Outlook", "Visual Studio Code", "Photoshop", "Figma", "Blender"}
    if (current_app_name in desktop_apps
        and len(all_elements) < 30
        and not get_active_browser_page()):  # don't double-wait for browser pages
        print(f"[ruby] UI scan looks broken ({len(all_elements)} elements) — quick retry", flush=True)
        time.sleep(0.3)
        all_elements = get_all_elements(current_app_name)
        print(f"[ruby] retry scan: {len(all_elements)} elements", flush=True)

    # Browser mid-navigation detection. Two triggers:
    #   1. Absolute: UIA count < 50 (page is clearly not loaded)
    #   2. Relative: UIA count dropped to <40% of the PREVIOUS step's count
    #      (catches cases where previous page had 250+ elements and current
    #      has 90 — that's mid-navigation even though 90 > 50)
    is_browser_flow = bool(current_vision_descriptions)
    if step_idx > 0 and is_browser_flow:
        from ui_elements import get_ui_elements as _get_ui
        uia_count = 0
        try:
            _uia_only = _get_ui(app_name=current_app_name)
            uia_count = len(_uia_only) if _uia_only else 0
        except Exception:
            uia_count = len(all_elements)
        prev_count = globals().get("_last_step_uia_count", 0)
        absolute_drop = uia_count < 50
        relative_drop = (
            prev_count > 100 and uia_count < int(prev_count * 0.4)
        )
        # Rule 3: URL stability check — detect SPA navigation even when
        # element count doesn't drop much. Compare current browser URL
        # against the URL at the previous step. If they differ, the
        # page may still be mid-navigation even if elements look OK.
        current_url_now = ""
        try:
            page = get_active_browser_page()
            if page:
                current_url_now = page.get("url", "")
        except Exception:
            pass
        prev_url = globals().get("_last_step_browser_url", "")
        url_just_changed = (
            prev_url and current_url_now and prev_url != current_url_now
        )
        if absolute_drop or relative_drop or url_just_changed:
            if absolute_drop:
                reason = "<50 absolute"
            elif relative_drop:
                reason = f"drop {prev_count}->{uia_count}"
            else:
                reason = "url changed"
            print(f"[ruby] browser mid-navigation ({reason}) — settling 1.5s", flush=True)
            time.sleep(1.5)
            all_elements = get_all_elements(current_app_name)
            try:
                _fresh = _get_ui(app_name=current_app_name)
                uia_count = len(_fresh) if _fresh else uia_count
            except Exception:
                pass
            print(f"[ruby] post-settle scan: {len(all_elements)} elements", flush=True)
            # Second settle: LinkedIn, Gmail etc. have 150-300 normal elements.
            # If we're still under 100, the page is STILL loading — wait another
            # 2s and rescan. Prevents stale cache hits from matching against
            # a mid-load sidebar where target hasn't rendered yet.
            if uia_count < 100:
                print(f"[ruby] still loading ({uia_count} UIA) — second settle 2s", flush=True)
                time.sleep(2.0)
                all_elements = get_all_elements(current_app_name)
                try:
                    _fresh2 = _get_ui(app_name=current_app_name)
                    uia_count = len(_fresh2) if _fresh2 else uia_count
                except Exception:
                    pass
                print(f"[ruby] second-settle scan: {len(all_elements)} elements", flush=True)
        globals()["_last_step_uia_count"] = uia_count
        globals()["_last_step_browser_url"] = current_url_now

    # ── Agent 2: Executor ───────────────────────────────────────────
    if not guidance_running:
        return

    vision_desc = (
        current_vision_descriptions[step_idx]
        if step_idx < len(current_vision_descriptions)
        else ""
    )
    # is_browser_step — tells executor it can use live vision describe on
    # steps 2+ where the upfront batch description wasn't valid. We know
    # it's a browser step if we populated any vision description for this
    # plan (the batch call runs only in browser context).
    is_browser_step = bool(current_vision_descriptions)
    exec_result = executor.execute(
        step_idx, step_text, target_name, current_app_name, all_elements,
        strict_match=current_routine_is_video,
        recorded_xy=recorded_xy,
        vision_description=vision_desc,
        is_browser_step=is_browser_step,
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
                print(f"[ruby] long label ({len(matched_label)} chars) — wider gating radius {gating_radius}", flush=True)
            else:
                gating_radius = None  # use watcher's default

            # Detect text-input steps — steps that ask the user to TYPE rather
            # than click. These can't be gated on mouse clicks, so the watcher
            # listens for keystrokes instead.
            step_lower = (step_text or "").lower().strip()
            is_text_input_step = bool(
                step_lower.startswith("type ")
                or step_lower.startswith("enter ")
                or step_lower.startswith("write ")
                or step_lower.startswith("input ")
                or step_lower.startswith("paste ")
                or "type your" in step_lower
                or "enter your" in step_lower
                or "write your" in step_lower
            )
            if is_text_input_step:
                print(f"[ruby] text-input step detected — will advance on typing", flush=True)

            def _gated_next(idx=step_idx, tname=target_name, txy=target_xy,
                             snap=pre_snap, radius=gating_radius,
                             is_text=is_text_input_step):
                # Narration-only step → short fixed delay, nothing to gate on
                if not tname or not txy or txy == (0, 0):
                    time.sleep(NARRATION_DELAY)
                    if guidance_running:
                        run_step_with_critic(idx + 1)
                    return

                # Action-gated: wait until we see the user did it
                if step_watcher and step_watcher.wait_for_step_complete(
                    tname, txy, snap, timeout=GATE_TIMEOUT,
                    click_radius=radius, is_text_input=is_text,
                ):
                    if guidance_running:
                        # Brief pause for UI to respond to the click, then
                        # advance. 0.15s is enough for most native apps;
                        # browser pages get a separate mid-nav settle in
                        # run_step_with_critic if they need more time.
                        time.sleep(0.15)
                        run_step_with_critic(idx + 1)
                else:
                    if guidance_running:
                        voice_output.speak("Take your time. Say skip if you want to move on.")
                        if step_watcher and step_watcher.wait_for_step_complete(
                            tname, txy, snap, timeout=GATE_TIMEOUT,
                            click_radius=radius, is_text_input=is_text,
                        ):
                            if guidance_running:
                                time.sleep(0.4)
                                run_step_with_critic(idx + 1)

            threading.Thread(target=_gated_next, daemon=True).start()
        return

    # Element not found — one quick retry (0.5s for UI to settle), then give up
    print(f"[ruby] '{target_name}' not found — quick retry...", flush=True)
    time.sleep(0.5)

    if not guidance_running:
        return

    # Retry with fresh scan
    # Show pulsing "locating" feedback so the user knows Ruby is working
    # on this step (especially useful during slow browser vision calls).
    try:
        if overlay is not None:
            overlay.show_loading(f"Locating: {step_text[:50]}")
    except Exception:
        pass

    all_elements = get_all_elements(current_app_name)
    vision_desc = (
        current_vision_descriptions[step_idx]
        if step_idx < len(current_vision_descriptions)
        else ""
    )
    # is_browser_step — tells executor it can use live vision describe on
    # steps 2+ where the upfront batch description wasn't valid. We know
    # it's a browser step if we populated any vision description for this
    # plan (the batch call runs only in browser context).
    is_browser_step = bool(current_vision_descriptions)
    exec_result = executor.execute(
        step_idx, step_text, target_name, current_app_name, all_elements,
        strict_match=current_routine_is_video,
        recorded_xy=recorded_xy,
        vision_description=vision_desc,
        is_browser_step=is_browser_step,
    )

    if not guidance_running:
        return

    if critic_agent.validate(exec_result)["pass"]:
        session_results.append({"step": step_idx, "pass": True})
    else:
        # Element not found — skip the web/Tavily detour entirely.
        # Tell the user we can't see it and advance on ANY click.
        print(f"[ruby] '{target_name}' not found — skipping to next step on any click", flush=True)
        overlay.show_step(
            f"I can't see '{target_name}'. Click it yourself and I'll continue.", 300, 200
        )
        voice_output.speak(
            f"I can't see {target_name}. Click on it and I'll move on."
        )
        session_results.append({"step": step_idx, "pass": False})
        memory.log_event("step_failed", {
            "app_name": current_app_name,
            "element_label": target_name,
            "reason": "not visible",
        })
        # Wait for ANY click anywhere, then advance
        if guidance_running:
            threading.Thread(
                target=_wait_any_click_then_advance, args=(step_idx,), daemon=True
            ).start()
        return

    if guidance_running:
        threading.Timer(STEP_DELAY, lambda idx=step_idx: run_step_with_critic(idx + 1)).start()


def _wait_any_click_then_advance(step_idx: int):
    """Wait for any mouse click anywhere on screen, then advance to the next step.
    Used when we couldn't find the target and told the user to click it themselves."""
    from step_watcher import _get_shared_hook
    hook = _get_shared_hook()
    hook.last_click_xy = None
    # Wait up to 20 seconds for a click (user may be reading the screen)
    for _ in range(200):
        if not guidance_running:
            return
        if hook.last_click_xy is not None:
            print(f"[ruby] got any-click at {hook.last_click_xy} — advancing", flush=True)
            time.sleep(0.3)
            if guidance_running:
                run_step_with_critic(step_idx + 1)
            return
        time.sleep(0.1)
    # Timeout: advance anyway so we don't get stuck
    if guidance_running:
        run_step_with_critic(step_idx + 1)


def _try_web_fallback_replan(app_name: str, task: str, missing_target: str) -> "dict | None":
    """Use Tavily to fetch fresh docs for the user's task, then re-run the
    planner with that context to generate a new step plan.

    Returns {'steps': [...], 'target_elements': [...]} on success, None on failure.
    Called at most once per session from the retry path of run_step_with_critic.
    """
    try:
        query = f"how to {task} in {app_name}"
        print(f"[ruby] web fallback: searching for '{query}'", flush=True)
        voice_output.speak("Checking the docs.")

        # Scope the search to the app's likely docs domain if we can
        include_domains = _docs_domains_for(app_name)
        result = backend.search_web(query, max_results=3, include_domains=include_domains)
        if not isinstance(result, dict):
            return None

        sources = result.get("sources", []) or []
        answer = (result.get("answer") or "").strip()
        if not sources and not answer:
            print("[ruby] web fallback: no results", flush=True)
            return None

        # Build a compact context block
        ctx_parts = []
        if answer:
            ctx_parts.append(f"SUMMARY: {answer}")
        for s in sources[:3]:
            title = (s.get("title") or "").strip()
            content = (s.get("content") or "").strip().replace("\n", " ")
            if content:
                ctx_parts.append(f"[{title}] {content[:800]}")
        web_context = "\n\n".join(ctx_parts)[:3500]

        if not web_context:
            return None

        # Re-plan with the fresh docs + current browser context
        browser_url = ""
        browser_title = ""
        try:
            page = get_active_browser_page()
            if page:
                browser_url = page.get("url", "")
                browser_title = page.get("title", "")
        except Exception:
            pass

        # Re-scan UI to get current elements (may have changed since initial scan)
        fresh = get_all_elements(app_name)
        ui_names = [e.get("label", "") for e in fresh[:100] if e.get("label")]

        plan = planner.plan(
            app_name, task, ui_names,
            current_url=browser_url, page_title=browser_title,
            web_context=web_context,
        )
        steps = plan.get("steps", [])
        targets = plan.get("target_elements", [])
        if not steps:
            return None
        return {"steps": steps, "target_elements": targets}
    except Exception as e:
        print(f"[ruby] web fallback error: {e}", flush=True)
        return None


def _docs_domains_for(app_name: str) -> list:
    """Return relevant docs domains to restrict the Tavily search to.
    Empty list = unrestricted search."""
    name = (app_name or "").lower()
    mapping = {
        "word": ["support.microsoft.com", "learn.microsoft.com"],
        "excel": ["support.microsoft.com", "learn.microsoft.com"],
        "powerpoint": ["support.microsoft.com"],
        "linkedin": ["linkedin.com"],
        "github": ["docs.github.com", "github.com"],
        "figma": ["help.figma.com", "figma.com"],
        "notion": ["notion.so", "notion.com"],
        "gmail": ["support.google.com"],
        "google docs": ["support.google.com"],
        "google sheets": ["support.google.com"],
        "youtube": ["support.google.com"],
        "slack": ["slack.com"],
        "discord": ["support.discord.com"],
        "visual studio code": ["code.visualstudio.com"],
        "chatgpt": ["help.openai.com"],
        "claude": ["support.anthropic.com", "docs.anthropic.com"],
    }
    for key, domains in mapping.items():
        if key in name:
            return domains
    return []  # unrestricted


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
    print(f"[ruby] Session: {passed}/{len(session_results)} steps passed", flush=True)

    # Process queued commands — preserve the app snapshot from when the
    # command was queued, so it runs against the same app the user was
    # talking to (not whatever window happens to be focused now).
    if pending_queries:
        queued_item = pending_queries.pop(0)
        if isinstance(queued_item, dict):
            queued_text = queued_item.get("text", "")
            queued_app = queued_item.get("app_name", "")
        else:
            # Back-compat for any raw-string entries left in the queue
            queued_text = str(queued_item)
            queued_app = ""
        print(f"[ruby] Processing queued: '{queued_text}' (app: {queued_app or 'auto-detect'})", flush=True)
        voice_output.speak_and_wait("Now handling your next request.")
        threading.Thread(
            target=process_command,
            args=(queued_text,),
            kwargs={"forced_app": queued_app},
            daemon=True,
        ).start()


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
            print(f"[ruby] finish_recording during stop failed: {e}", flush=True)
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
        print("[ruby] Video learning cancellation requested.", flush=True)
    elif recording_in_progress:
        # finish_recording already spoke
        print("[ruby] Recording stopped via stop_session.", flush=True)
    else:
        voice_output.speak("Okay, stopped. What else do you need?")
    print("[ruby] Guidance stopped. Session still active.", flush=True)


def start_session_from_gui():
    """Flip Ruby into an active session without needing the wake word.
    Called by the GUI Start button — equivalent to saying 'Ruby'."""
    global session_active
    if not session_active:
        session_active = True
        if voice_input is not None:
            voice_input.session_active = True
        if voice_output is not None:
            try: voice_output.speak("Yes, how can I help?")
            except Exception as e:
                print(f"[ruby] start_session speak failed: {e}", flush=True)
        print("[ruby] Session activated via GUI Start button", flush=True)
    try:
        from gui.signals import get_bus
        get_bus().status_changed.emit("● Active — speak any command")
    except Exception:
        pass


def shutdown_session():
    """Fully shut down — requires 'Ruby' again to restart."""
    global session_active, guidance_running, current_steps, current_step_index
    guidance_running = False
    session_active = False
    if voice_input is not None:
        voice_input.session_active = False
    if executor is not None:
        executor.cancel()
    if video_learner:
        video_learner.cancel()
    if voice_output is not None:
        voice_output.stop()
    current_steps = []
    current_step_index = 0
    if overlay is not None:
        overlay.hide_cursor()
    if memory is not None:
        try: memory.distill_session()
        except Exception: pass
    if voice_output is not None:
        try: voice_output.speak("Goodbye! Say Ruby when you need me again.")
        except Exception: pass
    print("[ruby] Session fully closed.", flush=True)
    try:
        from gui.signals import get_bus
        get_bus().status_changed.emit("○ Say 'Ruby' to start")
    except Exception:
        pass


def sign_out_and_show_auth(current_main_window=None):
    """Sign out, close the main window, and reopen the auth window —
    all inside the same QApplication so the process keeps running.

    Called from the Settings → Account → Sign out button."""
    # Kill any in-flight session
    shutdown_session()
    # Tear down sync
    globals()["sync_client"] = None
    try:
        from auth import AuthClient
        backend_url = backend.base_url if backend else "http://localhost:3000"
        auth_client = AuthClient(backend_url=backend_url)
        auth_client.sign_out()
    except Exception as e:
        print(f"[ruby] signout failed: {e}", flush=True)

    # Reopen the auth window before closing the main one so Qt's
    # "last window closed" handler doesn't quit the app.
    try:
        from gui.auth.auth_window import AuthWindow
        from gui.main_window import RubyMainWindow
        from sync import RoutineSync

        auth_window = AuthWindow(auth_client)

        def _on_signed_in(user: dict):
            print(f"[ruby] Signed in as {user.get('email', '?')}", flush=True)
            auth_window.close()
            sync_client = RoutineSync(auth_client, memory)
            globals()["sync_client"] = sync_client
            import threading as _t
            _t.Thread(target=sync_client.pull_on_launch, daemon=True).start()
            memory.on_routine_changed(lambda: _sync_push_all(sync_client))
            new_main = RubyMainWindow(auth_client=auth_client, sync_client=sync_client)
            new_main.show()

        auth_window.signed_in.connect(_on_signed_in)
        auth_window.show()

        # Close the main window last so we never have zero visible windows
        if current_main_window is not None:
            current_main_window.close()
    except Exception as e:
        print(f"[ruby] could not reopen auth window: {e}", flush=True)


def advance_step():
    global current_step_index
    current_step_index += 1
    if current_step_index >= len(current_steps):
        finish_session(success=True)
        return
    run_step_with_critic(current_step_index)


def on_command(transcript: str):
    global session_active, guidance_running, current_steps, current_step_index
    global pending_rename_routine
    clean = transcript.strip().lower().rstrip(".").strip()

    # ── PENDING RENAME PROMPT ─────────────────────────────────────────
    # Ruby just asked "is this name good or rename?". Next utterance
    # decides: keep / rename / (anything else → clear the pending flag
    # and treat the utterance as a new command so the user isn't stuck).
    if pending_rename_routine:
        routine_name = pending_rename_routine
        _keep_words = (
            "keep", "yes", "yeah", "yep", "fine", "ok", "okay",
            "sure", "sounds good", "perfect", "leave it", "no change",
            "good name", "that's good", "thats good", "thats fine",
            "that's fine",
        )
        _rename_words = (
            "rename", "change it", "change name", "change the name",
            "new name", "different name", "update name", "not good",
            "change this",
        )
        import re as _re_rn
        is_rename = any(_re_rn.search(rf"\b{w}\b", clean) for w in _rename_words)
        is_keep = (
            any(_re_rn.search(rf"\b{w}\b", clean) for w in _keep_words)
            and not is_rename
        )
        print(f"[ruby] pending rename: keep={is_keep} rename={is_rename} utt='{clean}'", flush=True)
        if is_rename:
            pending_rename_routine = ""
            voice_output.speak("Okay, what should I call it?")
            try:
                from gui.signals import get_bus
                get_bus().ask_rename_routine.emit(routine_name)
            except Exception:
                pass
            return
        if is_keep:
            pending_rename_routine = ""
            voice_output.speak(
                f"Great. You can say 'do my {routine_name}' to replay it."
            )
            return
        # Neither keep nor rename. Give up on the prompt — the user is
        # issuing a new command. Clear the flag and fall through so the
        # normal router handles it. Don't strand them in rename-limbo.
        print(
            f"[ruby] pending rename cleared — treating '{clean}' as a new command",
            flush=True,
        )
        pending_rename_routine = ""
        # fall through to normal routing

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
        print(f"[ruby] dropped noise-only utterance: {transcript!r}", flush=True)
        return
    # If MOST words (>=70%) are noise AND total length is short, also drop
    if words and len(words) <= 4:
        noise_count = sum(1 for w in words if w.lower() in NOISE_WORDS)
        if noise_count / len(words) >= 0.7:
            print(f"[ruby] dropped mostly-noise short utterance: {transcript!r}", flush=True)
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
            print(f"[ruby] INSTANT stop-recording: '{transcript}'", flush=True)
            finish_recording()
            return
        if shutdown_re.search(clean):
            print(f"[ruby] INSTANT shutdown during recording: '{transcript}'", flush=True)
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
            print(f"[ruby] INSTANT stop-learning: '{transcript}'", flush=True)
            stop_session()
            return
        if shutdown_re.search(clean):
            print(f"[ruby] INSTANT shutdown during learning: '{transcript}'", flush=True)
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
    # Whisper commonly mishears "do my X" as "to my X" — accept both.
    # "to" alone is too generic, but "to my" is unambiguous as a routine cue.
    replay_re = re.compile(
        r"\b(?:do|run|play|start|execute|launch|to)\s+my\s+(.+?)(?:\s+routine|\s+workflow|\?|\.|$)"
        r"|\b(?:do|run|play|start|execute|launch)\s+(.+?)(?:\s+routine|\s+workflow|\?|\.|$)",
        re.IGNORECASE,
    )
    rm = replay_re.search(clean)
    if rm and not guidance_running and (not recorder or not recorder.is_recording()):
        candidate = (rm.group(1) or rm.group(2) or "").strip().rstrip(".,?!")
        if candidate and len(candidate) >= 2:
            try:
                routine = memory.get_routine(candidate)
            except Exception:
                routine = None
            if routine:
                print(f"[ruby] INSTANT replay match: '{candidate}' -> {routine.get('name')}", flush=True)
                # Set up app context like process_command would
                global current_app_name
                current_app_name = detect_app(transcript)
                if not session_active:
                    globals()["session_active"] = True
                threading.Thread(target=run_routine, args=(candidate,), daemon=True).start()
                return

    # Shutdown should ALWAYS work even if guidance is running
    if shutdown_re.search(clean):
        print(f"[ruby] INSTANT shutdown: '{transcript}'", flush=True)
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

    print(f"[ruby] Command: {transcript}", flush=True)

    # If guidance is running — FAST local check first, then LLM
    if guidance_running:
        # INSTANT stop check — no API call needed
        stop_signals = [
            "stop", "cancel", "quit", "enough", "shut up", "shut down",
            "not this", "nevermind", "never mind", "abort", "halt",
            "shut the fuck", "fuck off", "forget it", "forget that",
        ]
        skip_signals = ["skip", "next", "move on"]

        if any(s in clean for s in stop_signals):
            print("[ruby] INSTANT stop.", flush=True)
            stop_session()
            return

        if any(s in clean for s in skip_signals):
            print("[ruby] INSTANT skip.", flush=True)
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
            print(f"[ruby] INSTANT replace (strong signal) — '{transcript}'", flush=True)
            stop_session()
            time.sleep(0.3)
            threading.Thread(target=process_command, args=(transcript,), daemon=True).start()
            return

        # Otherwise → ask LLM whether it REPLACES or QUEUES.
        # Runs in background so it never blocks the main voice thread.
        def _classify_and_route(text=transcript):
            # First pass: LLM-aware stop check. Catches phrasings our regex
            # missed — "shut the fuck down", "I'm done", "that's enough",
            # "forget all this", etc. Fast model, ~300ms.
            try:
                stop_result = backend.classify_stop(text, "guidance")
                if stop_result and stop_result.get("is_stop"):
                    print(f"[ruby] LLM stop detected (guidance): '{text}'", flush=True)
                    stop_session()
                    return
            except Exception as e:
                print(f"[ruby] classify_stop failed (guidance): {e}", flush=True)

            parsed = backend.parse_command(
                text, current_app_name,
                guidance_active=True, current_task=current_task,
            )
            relation = parsed.get("relation", "queue")
            print(f"[ruby] Mid-guidance relation: {relation} for '{text}'", flush=True)
            if relation == "replace":
                stop_session()
                time.sleep(0.3)
                threading.Thread(target=process_command, args=(text,), daemon=True).start()
            else:
                # Capture the app that was active when the user spoke so
                # the queued command doesn't run against whatever app is
                # focused when the queue is processed later.
                pending_queries.append({"text": text, "app_name": current_app_name})
                print(f"[ruby] Queued: '{text}' (app snapshot: {current_app_name})", flush=True)
                voice_output.speak("Got it, I'll do that next.")

        threading.Thread(target=_classify_and_route, daemon=True).start()
        return

    if not session_active:
        session_active = True
        print("[ruby] Session started.", flush=True)
        try:
            from gui.signals import get_bus
            get_bus().status_changed.emit("● Active — speak any command")
        except Exception:
            pass
    threading.Thread(target=process_command, args=(transcript,), daemon=True).start()


# ══════════════════════════════════════════════════════════════════════
#  SMART WHISPER PROMPT — static core + per-call app/routines/learned
# ══════════════════════════════════════════════════════════════════════

# ~20 tokens — command words Whisper consistently mishears ("top" → "stop", etc.)
_STATIC_WHISPER_VOCAB = [
    "ruby", "stop", "shutdown", "record", "recording", "replay",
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


def _sync_push_all(sync_client):
    """Called on any routine change — pushes the changed routine to cloud.
    The memory change hook doesn't tell us WHICH routine changed, so we
    do a simple 'push most recent' strategy. Good enough for v1."""
    try:
        routines = memory.list_routines_full() if memory else []
        if routines:
            # Push the most recently updated one (heuristic)
            latest = max(routines, key=lambda r: r.get("created_at", 0) or 0)
            sync_client.push(latest)
    except Exception as e:
        print(f"[sync] push hook error: {e}", flush=True)


# ══════════════════════════════════════════════════════════════════════
#  MAIN — Initialize all agents and start
# ══════════════════════════════════════════════════════════════════════

def main():
    global overlay, voice_input, voice_output, backend
    global planner, executor, critic_agent, search_agent, memory, step_watcher
    global video_learner

    _boot = time.time()
    print("[ruby] Starting Ruby...", flush=True)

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

    overlay = RubyOverlay()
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
        backend=backend,
    )
    voice_input.start()

    video_learner = VideoLearner(
        voice_input=voice_input,
        voice_output=voice_output,
        backend=backend,
        memory=memory,
        save_callback=save_routine_with_conflict_check,
    )

    print(f"[ruby] Ready in {time.time()-_boot:.1f}s. Say 'Ruby'.", flush=True)

    # ── GUI ────────────────────────────────────────────────────────
    # The PySide6 control panel runs as the main-thread event loop.
    # All existing subsystems (voice, overlay, browser bridge, hooks)
    # run on daemon threads and keep working under QApplication.exec().
    try:
        from PySide6.QtWidgets import QApplication
        from gui.main_window import RubyMainWindow
        from gui.auth.auth_window import AuthWindow
        from auth import AuthClient
        from sync import RoutineSync

        qt_app = QApplication.instance() or QApplication(sys.argv)
        # Tray was removed — closing the main window should quit the app.
        qt_app.setQuitOnLastWindowClosed(True)

        # Tell Windows this process has its own app ID so the taskbar shows
        # our icon instead of the generic Python one.
        if sys.platform == "win32":
            try:
                ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("com.ruby.app")
            except Exception:
                pass

        # Process-wide app icon (picked up by Windows taskbar + macOS dock)
        try:
            from gui.assets import get_app_icon
            qt_app.setWindowIcon(get_app_icon())
        except Exception:
            pass

        # Auth gate — try to restore a cached session first
        auth_client = AuthClient(backend_url=backend.base_url if backend else "http://localhost:3000")
        has_session = auth_client.load_session()

        # Make sync_client accessible from the GUI (module-level attribute)
        globals()["sync_client"] = None

        if has_session:
            print(f"[ruby] Signed in as {auth_client.email}", flush=True)
            sync_client = RoutineSync(auth_client, memory)
            globals()["sync_client"] = sync_client
            threading.Thread(target=sync_client.pull_on_launch, daemon=True).start()
            memory.on_routine_changed(lambda: _sync_push_all(sync_client))
            window = RubyMainWindow(auth_client=auth_client, sync_client=sync_client)
            window.show()
        else:
            # Show auth window, then main window on success
            auth_window = AuthWindow(auth_client)

            def _on_signed_in(user: dict):
                print(f"[ruby] Signed in as {user.get('email', '?')}", flush=True)
                auth_window.close()
                sync_client = RoutineSync(auth_client, memory)
                globals()["sync_client"] = sync_client
                threading.Thread(target=sync_client.pull_on_launch, daemon=True).start()
                memory.on_routine_changed(lambda: _sync_push_all(sync_client))
                main_window = RubyMainWindow(auth_client=auth_client, sync_client=sync_client)
                main_window.show()

            auth_window.signed_in.connect(_on_signed_in)
            auth_window.show()

        exit_code = qt_app.exec()
    except Exception as e:
        print(f"[ruby] GUI failed to launch: {e}", flush=True)
        # Fall back to headless loop so voice still works
        try:
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            pass
        exit_code = 0

    print("\n[ruby] Shutting down...", flush=True)
    try: voice_input.stop()
    except Exception: pass
    try: memory.distill_session()
    except Exception: pass
    try: shutdown_hook()
    except Exception: pass
    if overlay:
        try: overlay.quit()
        except Exception: pass
    sys.exit(exit_code)


if __name__ == "__main__":
    os.environ["HF_HUB_DISABLE_SYMLINKS_WARNING"] = "1"
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        pass
    main()
