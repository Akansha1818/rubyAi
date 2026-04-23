# Ruby — macOS Build Brief (hand-off for co-founder's Claude Code)

**Read this entire file before writing any code.** This single document is the source of truth for building the macOS version of Ruby. If something is ambiguous, default to "match the Windows build in [Ruby-Windows/](Ruby-Windows/) exactly."

**Goal:** produce `Ruby-macOS/` — a macOS-native desktop app that has every feature, every GUI screen, and the same replay accuracy as the working Windows version in this repo. Shared backend (`ruby-api/`) stays as-is; shared browser extension (`ruby-browser-extension/`) stays as-is. Only the desktop client changes.

**Non-negotiables:**
- Feature parity with Windows — every voice command, every GUI screen, every settings toggle.
- Accuracy parity — the element matcher and replay pipeline must hit the same ~95% rate on native apps, ~70% on Electron.
- Visual parity — same Wispr Flow-inspired layout, same fonts, same colors, same animations.
- Offline-first — routines persist locally in a macOS-appropriate path, cloud sync is additive.
- No new dependencies on the backend or the browser extension.

**What you are NOT doing:**
- Not porting file-by-file. You're rebuilding from scratch using the Windows app as the behavioral spec.
- Not touching `ruby-api/` — it's already deployed and shared.
- Not touching `ruby-browser-extension/` — Chrome/Edge/Firefox manifest + content script already works cross-platform.
- Not re-building the Supabase schema — already provisioned.

---

## How to use this doc with Claude Code

Your co-founder (you) has Claude Code Max AND the full Windows repo cloned locally. Drop this entire file into the conversation with instructions like:

> "Read `RUBY_MACOS_BUILD_BRIEF.md`. The working Windows version is in `Ruby-Windows/` in this repo — read whatever files you need from it as behavioral reference. Build `Ruby-macOS/` at the repo root matching the spec. Write the macOS code from scratch — do NOT copy Windows-specific code (ctypes, win32, pywinauto, pygame, pystray). Stop after each numbered phase so I can verify before moving on."

Claude Code will work through the phases. Do not let it skip phases or claim a feature works without running the verification steps in each phase. The `Ruby-Windows/` tree is your ground truth — every time the brief says "match Windows," go read the referenced file and reproduce the behavior faithfully.

---

## 0 — What Ruby is (one paragraph)

Ruby is a voice-driven desktop assistant. User says *"Ruby, add a table in Word"* — Ruby scans the UI tree of the foreground app, asks an LLM for ordered steps, animates a glowing hot-pink cursor to each element, waits for the user to actually click (action-gated), advances. Also learns routines from recorded clicks (*"Ruby, record my export routine"*) and from narrated YouTube tutorials (*"Ruby, watch this tutorial and save it as my export flow"*). Replays hands-free. Has a PySide6 control panel for managing routines, a Wispr Flow-style auth screen, OTP email verification, Google OAuth, cloud sync, and settings.

---

## 1 — Stack (what to install)

**Language:** Python 3.11+. Use `pyenv` or `brew install python@3.11`.

**`Ruby-macOS/requirements.txt`:**

```
PySide6>=6.6
sounddevice>=0.4.6
webrtcvad>=2.0.10
numpy>=1.26
requests>=2.31
Pillow>=10.2
mss>=9.0.1
edge-tts>=6.1.9
yt-dlp>=2024.1.0
imageio-ffmpeg>=0.5.0
keyring>=24.0
platformdirs>=4.0

# macOS platform bridges — DO NOT remove. These are how the app reads
# UI trees, captures input, and activates windows.
pyobjc-framework-Cocoa>=10.0
pyobjc-framework-Quartz>=10.0
pyobjc-framework-ApplicationServices>=10.0
pyobjc-framework-AppKit>=10.0
```

**Do NOT install:** `comtypes`, `pywin32`, `pywinauto`, `uiautomation`, `pystray`, `pygetwindow` — Windows-only, not needed on mac.

**System deps:**
- `brew install ffmpeg` (yt-dlp + imageio-ffmpeg need a native ffmpeg for audio extraction from downloaded tutorial videos).

**Environment:**

```bash
cd Ruby-macOS
python3.11 -m venv .venv
source .venv/bin/activate
pip install -U pip
pip install -r requirements.txt
```

---

## 2 — Backend contract (don't change this, just use it)

The backend lives in [`ruby-api/`](ruby-api/) and is deployed at `https://ruby-api.vercel.app` (override with `RUBY_BACKEND_URL` env var, default `http://localhost:3000`).

**Core pipeline endpoints — all POST, `Content-Type: application/json`:**

| Endpoint | Purpose | Request (keys) | Response (keys) |
|---|---|---|---|
| `/api/parse-command` | voice transcript → intent | `transcript, active_app, guidance_active, current_task` | `intent ("guide"\|"record"\|"replay"\|"watch_video"\|"stop"\|…), target, relation ("replace"\|"queue"\|"none")` |
| `/api/transcribe` | audio → text | `audio_base64, format ("wav"), prompt, language` | `text, segments[]` |
| `/api/steps` | app + task → step plan | `app_name, command, screenshot_base64?, ui_element_names[], current_url?, page_title?, web_context?` | `steps[], target_elements[]` |
| `/api/search-steps` | expert plan with UI matching | `app_name, command, ui_element_names[], current_url?, page_title?, web_context?` | `steps[], target_elements[]` |
| `/api/search-web` | Tavily web search | `query, max_results, include_domains?` | `answer, sources[{url,title,content}]` |
| `/api/vision` | screenshot → element list | `screenshot_base64, active_app` | `elements[{label,x,y,w,h,type}]` |
| `/api/vision-step` | frame → element for video learning | `frame_base64, narration_context, app_name` | `target_element, confidence` |
| `/api/describe-elements` | batch vision for browser steps | `screenshot_base64, steps[], app_name` | `descriptions[]` |
| `/api/match-element` | LLM picks best candidate | `target, candidates[], app_name, context?` | `index, reason` |
| `/api/target-aliases` | label variants for a target | `target, app_name` | `aliases[]` |
| `/api/video-steps` | transcript → routine steps | `transcript, app_name, segments?` | `steps[]` |
| `/api/classify-stop` | is this utterance a stop? | `transcript, context` | `action ("stop"\|"ignore")` |
| `/api/resolve-conflict` | duplicate routine name | `transcript, existing_name, attempted_name` | `action, new_name?` |

**Auth endpoints:**

| Endpoint | Purpose | Shape |
|---|---|---|
| `POST /api/auth/signin` | email+password → session | returns `{access_token, refresh_token, user}` or `{error, reason}` (reasons: `no_account`, `oauth_only`, `wrong_password`, `unverified`) |
| `POST /api/auth/signup` | create account | returns `{needs_verification: true}` when Supabase requires OTP |
| `POST /api/auth/verify-otp` | `{email, token}` | session tokens |
| `POST /api/auth/resend-otp` | `{email}` | `{ok}` |
| `POST /api/auth/forgot-password` | `{email}` | `{ok}` (no-op on OAuth-only accounts with `reason: "oauth_only"`) |
| `POST /api/auth/reset-password` | `{email, token, new_password}` | session tokens |
| `POST /api/auth/refresh` | `{refresh_token}` | session tokens |
| `GET /api/auth/oauth/start?provider=google&state=...&port=...` | browser handoff | redirect chain |
| `GET /api/auth/oauth/callback` | Supabase OAuth callback | redirects to `http://127.0.0.1:<port>/callback?access_token=...&refresh_token=...&state=...` |
| `GET /api/auth/me` | profile (authed) | `{user}`, bumps `profiles.last_active` |

**Routine sync (all require `Authorization: Bearer <access_token>`):**

| Endpoint | Purpose |
|---|---|
| `GET /api/routines/list` | pull user's routines |
| `POST /api/routines/upsert` | push `{name, display_name?, app_name, steps, resolution?, updated_at}` |
| `POST /api/routines/delete?name=X` | delete by name |

**Browser extension bridge:** the extension POSTs to the desktop client's local HTTP server. The endpoint must match the one the extension expects — see [ruby-browser-extension/background.js](ruby-browser-extension/background.js) `RUBY_ENDPOINT` (defaults to `http://127.0.0.1:48833/elements`). Your macOS client must start that same local server on the same port.

---

## 3 — Data contracts (the files you read/write locally)

**Data directory:** use `platformdirs.user_data_dir("Ruby", "Ruby")` which resolves to:
`~/Library/Application Support/Ruby/` on macOS.

Four files live there:

### `knowledge_base.json`

```json
{
  "apps": { "Word": { ... free-form notes ... } },
  "elements": { "Word:File": { "x": 42, "y": 18 } },
  "common_tasks": { ... },
  "routines": {
    "figma routine": {
      "name": "figma routine",
      "display_name": "Figma export",
      "app_name": "Figma",
      "created_at": 1728000000,
      "updated_at": 1728000100,
      "resolution": "2560x1440",
      "times_replayed": 3,
      "steps": [
        {"label": "File", "x": 42, "y": 18, "action": "click", "window_title": "Figma"},
        {"label": "Export", "x": 120, "y": 340, "action": "click"}
      ]
    }
  },
  "learned_vocabulary": { "word variant": "canonical", ... },
  "session_log": []
}
```

Every step object MAY include `{label, x, y, action, window_title?, unmatched?: bool}`. `unmatched: true` on a step means the coordinates were never resolved (source was a video tutorial); at replay time the executor re-resolves the element by label against the live UI.

### `settings.json`

Flat object. Keys (with defaults) — these MUST match the Windows keys one-for-one so cloud-synced settings don't break across platforms:

```json
{
  "theme": "light",
  "mic_threshold_normal": 450,
  "mic_threshold_exclusive": 1800,
  "tts_voice": "en-US-AvaNeural",
  "tts_speed_pct": 0,
  "click_radius": 80,
  "text_input_advance_sec": 2.0,
  "vision_fallback_enabled": true,
  "browser_context_enabled": true,
  "browser_ext_nudged": false
}
```

Expose a tiny `settings.py` module with `load()`, `save()`, `get(key, default)`, `set(key, value)`, and an `on_change(callback)` observer list so live-changed sliders take effect without restart.

### `alias_cache.json`, `plan_cache.json`, `vision_cache.json`, `sync_outbox.json`

- `alias_cache.json` — dict `{"<app>::<target>": [alias1, alias2, ...]}`, thread-safe, written from a daemon thread after each `set`.
- `plan_cache.json` — dict `{"<app>::<normalized_task>": {steps, target_elements, ts}}`, 30-day TTL, keyed on normalized (lowercased, punctuation-stripped) task text.
- `vision_cache.json` — dict `{"<url>::<step_text>": description}` for browser-only vision hybrid hints.
- `sync_outbox.json` — list of pending cloud mutations, replayed on next connectivity.

**Thread safety:** each cache file has a module-level `threading.Lock`. Writes snapshot under lock, then write to disk outside the lock. Same pattern as Windows.

### Keyring (Keychain on mac)

Service name: `ruby` (NOT `halo`). Three keys:
- `refresh_token` — Supabase refresh JWT.
- `user` — JSON-encoded profile dict (for offline launch).
- Nothing else goes in keyring. Access tokens stay in memory only.

Use the `keyring` Python package — cross-platform, uses Keychain on macOS automatically.

---

## 4 — The platform bridge (the part that's actually different on mac)

Every Windows file that imports `ctypes`, `comtypes`, `win32*` needs a macOS equivalent. **Preserve the public API**, rewrite the internals. Create these modules under `Ruby-macOS/platform_mac/`:

### `platform_mac/ui_scan.py`

```python
def get_all_elements(app_name: str | None = None, max_elements: int = 500) -> list[dict]:
    """Return [{"label", "x", "y", "w", "h", "type"}, ...] for the foreground
    app's UI tree. x/y are SCREEN coordinates of the element CENTER.

    Empty list on permission-denied. Do NOT raise — the agent framework
    treats empty scans as a signal to fall back to vision."""
```

Implementation: walk the AX tree via `ApplicationServices.AXUIElementCreateApplication(pid)` then recursively `AXUIElementCopyAttributeValue` for `kAXChildrenAttribute`, `kAXTitleAttribute`, `kAXRoleAttribute`, `kAXPositionAttribute`, `kAXSizeAttribute`, `kAXValueAttribute`. Unpack AXValueRef → CGPoint/CGSize via `AXValueGetValue`. Depth cap 20. Skip elements whose `title` is empty OR whose size is zero. Map `kAXRole...` strings to your `type` field (`Button`, `MenuItem`, `TextField`, `StaticText`, etc.).

Foreground app PID: `NSWorkspace.sharedWorkspace().frontmostApplication().processIdentifier()`.

```python
def find_element_by_name(
    target: str,
    elements: list[dict] | None = None,
    strict: bool = False,
    backend = None,
    app_name: str = "",
    context: str = "",
) -> dict | None:
    """Fuzzy label match. Must match Windows accuracy characteristics:

    Strict mode (replay a video-learned routine):
      - exact case-insensitive label match only
      - ranked by _rank_clickable (Button > MenuItem > Group > StaticText)
      - returns None on no hit

    Loose mode (live guidance):
      1. Exact match on label.lower()
      1.5. Try aliases from `alias_cache.get(app, target)` OR the static
           `_TARGET_ALIASES` dict (see Ruby-Windows/ui_elements.py for the
           Office-ribbon seed list — copy it verbatim).
      2. Substring / word-overlap scoring with majority-word rule
         (≥50% overlap BOTH directions, filtered by _real_words).
         Apply a 0.2 colon penalty for "Label: Value" matches.
         Reject matches where target is a substring of a longer
         unrelated label (e.g. "Settings & Privacy" must NOT match
         "Privacy & Terms").
      3. If still miss AND we have a backend, call /api/target-aliases
         once, cache forever, retry exact match.
      4. If still miss, return None. The caller will try vision fallback.
    """
```

This matcher is the critical accuracy surface. Read [Ruby-Windows/ui_elements.py](Ruby-Windows/ui_elements.py) lines 176-485 and reproduce the exact algorithm. `_rank_clickable`, `_expand_target_variants`, `_find_loose`, `_find_strict`, `_real_words`, the colon penalty, the alias fallback — all of it. Do NOT simplify.

### `platform_mac/input_hook.py`

```python
class _InputHook:
    last_click_xy: tuple[int, int] | None
    keystroke_count: int
    def start(self) -> None: ...
    def stop(self) -> None: ...

def get_shared_hook() -> _InputHook: ...
```

Implementation: `Quartz.CGEventTapCreate` on `kCGSessionEventTap` watching `kCGEventLeftMouseUp | kCGEventKeyDown`. Run on a dedicated thread with its own CFRunLoop. On mouse-up → update `last_click_xy = CGEventGetLocation(event)`. On key-down → `keystroke_count += 1`. **Requires Input Monitoring permission** (System Settings → Privacy → Input Monitoring). First run silently gets no events until granted — detect with `AXIsProcessTrustedWithOptions({kAXTrustedCheckOptionPrompt: True})` at startup and surface a banner in the Home tab.

### `platform_mac/window.py`

```python
def get_foreground_app() -> str:
    """Localized name of the frontmost app. E.g. 'Safari', 'Pages'."""

def bring_app_to_foreground(app_name: str) -> bool:
    """Activate the named app. Returns False if not running."""

def get_window_title(app_name: str = "") -> str:
    """Title of the frontmost window of the target app."""

def get_clipboard_text() -> str:
    """NSPasteboard.generalPasteboard().stringForType_(NSStringPboardType)"""
```

Implementations:
- `get_foreground_app`: `NSWorkspace.sharedWorkspace().frontmostApplication().localizedName()`.
- `bring_app_to_foreground`: iterate `runningApplications()`, find by `localizedName()`, call `activateWithOptions_(NSApplicationActivateIgnoringOtherApps)`. No `IsIconic`/`SW_RESTORE` dance needed — `activateWithOptions_` handles minimized state.
- `get_window_title`: `CGWindowListCopyWindowInfo(kCGWindowListOptionOnScreenOnly, kCGNullWindowID)` → find the window whose `kCGWindowOwnerName` matches the app and has the highest layer.
- `get_clipboard_text`: `NSPasteboard`.

### `platform_mac/screen_capture.py`

```python
def grab_screen_b64() -> str:
    """Full-screen PNG as base64 string. Used for vision fallback."""
```

Implementation: `PIL.ImageGrab.grab()` already works on mac. That's it. Requires Screen Recording permission — detect via `CGPreflightScreenCaptureAccess()` from `Quartz.CoreGraphics` and prompt with `CGRequestScreenCaptureAccess()`.

### `platform_mac/overlay.py`

```python
class RubyOverlay:
    def animate_to(self, x: int, y: int, step_text: str) -> None: ...
    def show_step(self, text: str, x: int, y: int) -> None: ...
    def hide_cursor(self) -> None: ...
    def show_loading(self, text: str) -> None: ...
    def clear_loading(self) -> None: ...
    def show_error(self, message: str) -> None: ...
    is_loading: bool  # public property
```

Implementation options (pick ONE):

**Option A — NSWindow transparent overlay (cleanest):**
- `NSWindow` borderless, `setLevel_(NSScreenSaverWindowLevel)` so it floats above everything including the menu bar.
- `setOpaque_(False)`, `setBackgroundColor_(NSColor.clearColor())`, `setIgnoresMouseEvents_(True)` so clicks pass through.
- An `NSView` subclass with `drawRect:` draws the cursor + step text pill.
- Animate via `QTimer` (PySide6) or `NSTimer` — whichever; tick at 60 FPS, interpolate position.
- Pulsing alpha for the "locating" state: `200 + 50 * sin(phase)` with phase incremented per tick.

**Option B — PySide6 frameless `QWidget` with `Qt.WindowStaysOnTopHint | Qt.FramelessWindowHint | Qt.Tool | Qt.WA_TranslucentBackground`:**
- Simpler if the rest of the GUI is Qt.
- Caveat: Qt's always-on-top doesn't always beat the macOS menu bar. If the cursor has to point at a menu bar item, you need NSWindow anyway. Start with Qt, fall back to NSWindow only if you hit the menu-bar case.

The Windows overlay uses pygame + Win32 layered windows. **Don't port pygame** — use Qt or NSWindow.

#### Visual design — match exactly

The overlay is the single most visible piece of Ruby. Match the Windows reference in [Ruby-Windows/overlay.py](Ruby-Windows/overlay.py) pixel-for-pixel.

**Palette (same across both platforms):**

```
BRAND_COLOR        = (255,  20, 120)   # #FF1478 — hot pink, main fill
BRAND_HIGHLIGHT    = (255, 140, 190)   # lighter pink for highlights
BRAND_SHADOW       = (200,  10,  90)   # deeper edge
BRAND_COLOR_ALPHA  = (255,  20, 120, 240)   # pill fill at ~94% opacity
ERROR_COLOR        = (220,  50,  50, 240)
```

**Cursor shape — flat hot-pink filled arrow with a soft pink halo.**

- Sharp triangular pointer tip at the top-left.
- Plump body flaring into the lower-right with a small tail notch.
- Solid `BRAND_COLOR` fill, antialiased outline in the same color (no white outline, no gradient).
- 3-pass outer halo: inflate the polygon by `+7px, +4px, +1px` and fill with `(255, 20, 120, 45)`, `(255, 20, 120, 75)`, `(255, 20, 120, 110)` respectively, painted bottom-up before the flat body.
- Design-space polygon (scale by `CURSOR_SCALE = 2.4`, translate by `(ox, oy) = (8, 8)` for halo padding):
  ```
  (0.5, 1.0), (1.5, 18.0), (8.5, 15.0),
  (12.5, 22.0), (15.5, 20.0), (11.0, 12.0), (17.5, 8.5)
  ```
- Cursor TIP sits at the click-target coordinate (not the centroid).

**Helper both platforms need:**
```python
@staticmethod
def _inflate_polygon(pts, pad):
    """Push each vertex outward from the centroid by `pad` pixels.
    Used for the halo-glow layering."""
    cx = sum(p[0] for p in pts) / len(pts)
    cy = sum(p[1] for p in pts) / len(pts)
    out = []
    for x, y in pts:
        dx, dy = x - cx, y - cy
        length = max(0.01, (dx*dx + dy*dy) ** 0.5)
        out.append((int(x + dx/length * pad), int(y + dy/length * pad)))
    return out
```

**Step-label pill — hot pink, fully rounded, white text, with halo glow:**
- Background `BRAND_COLOR_ALPHA` (or error-red, or pulse during loading).
- Fully rounded: `radius = box_h / 2`.
- Horizontal padding 24px, vertical padding 12px.
- Text rendered in white, ~14px semibold.
- Position: to the right of the cursor by `(cw - 6, ch * 0.25)`. If pill would spill off right edge, flip left of the cursor. If pill would spill off bottom, snap to `screen_h - box_h - 10`.
- Halo glow around the pill: paint the pill surface inside a larger sub-surface with 14px padding, then draw 3 expanded rounded rects with alpha `32, 55, 90` (outer → inner) in the same brand color before stamping the solid pill on top.

**Loading pulse — the "reload" animation you see between steps:**
- `show_loading(text)` flips `is_loading = True` and sets `step_text = text`.
- While loading, the pill's fill alpha pulses via `alpha = int(200 + 50 * sin(self._loading_phase))` where `_loading_phase += 0.08` per frame.
- Fires at the top of every `run_step_with_critic()` call in `app.py` — `overlay.show_loading(f"Locating: {step_text[:40]}")`.
- Cleared by `animate_to()` which sets `is_loading = False`.

**Error state:**
- `show_error(message)` swaps the pill to `ERROR_COLOR`, shows the message, and auto-clears after 3 seconds via a `threading.Timer`.

**Transparency trick:**
- Windows uses a color-key transparent pygame window. On macOS use a genuinely transparent `NSWindow` / `QWidget` — no color key needed. Skip the `TRANSPARENT_COLOR` constant and the `pygame.display.set_mode` magenta-key pattern entirely.

**Rendering cadence:** 30 FPS is fine. Interpolate cursor position with easing: `self.cursor_x += (self.target_x - self.cursor_x) * 0.12` each frame.

### `platform_mac/browser_bridge.py`

A tiny HTTP server on `127.0.0.1:48833` that receives POSTs from the browser extension. Portable code — copy the semantic from [Ruby-Windows/browser_bridge.py](Ruby-Windows/browser_bridge.py) directly, no platform-specific logic inside.

**Endpoints it must serve:**
- `POST /elements` — extension posts `{url, title, elements[], timestamp}`. Store in `_browser_page` global with a 10s freshness window.

Also expose `is_extension_alive() -> bool` that returns True if `_browser_page["last_update"]` is within 10s.

---

## 5 — The portable core (copy semantics, not code)

These modules have zero platform-specific code. Write them fresh for macOS but use the Windows versions as the spec. Don't change behavior without reading the corresponding Windows file first.

| Module | What it does | Windows reference |
|---|---|---|
| `memory.py` | MemoryStore: save/get/list/delete/rename routines, log events, distill session, learn_vocabulary dict | [Ruby-Windows/memory.py](Ruby-Windows/memory.py) |
| `voice_input.py` | Mic capture → VAD → Groq Whisper via /api/transcribe. Wake-word regex `\b(ruby\|hey ruby)\b`. Pre-roll ring buffer (400ms) so leading words aren't clipped. `WAKE_PHRASE`, `ENERGY_THRESHOLD_*` read from settings live. | [Ruby-Windows/voice_input.py](Ruby-Windows/voice_input.py) |
| `voice_output.py` | edge-tts. `reload_voice()` method for live voice changes from settings. `speak(text)` is non-blocking. Parallel-safe with cursor animation (used during non-intro steps). | [Ruby-Windows/voice_output.py](Ruby-Windows/voice_output.py) |
| `backend_client.py` | Thin HTTP wrapper around all the /api/* endpoints. Timeout 8s default. Never raises — returns `{error: "..."}` on failure so callers can degrade. | [Ruby-Windows/backend_client.py](Ruby-Windows/backend_client.py) |
| `recorder.py` | Reads `input_hook.last_click_xy` → scans UI → matches closest element (<30px) → appends `{label, x, y, action:"click", window_title}`. | [Ruby-Windows/recorder.py](Ruby-Windows/recorder.py) |
| `step_watcher.py` | Logic layer on top of the input hook: `wait_for_step_complete(target, xy, pre_snapshot, timeout, click_radius, is_text_input)` — detects focus change, new elements, target vanished, or click within CLICK_RADIUS. | [Ruby-Windows/step_watcher.py](Ruby-Windows/step_watcher.py) |
| `video_learner.py` | yt-dlp → ffmpeg → /api/transcribe → /api/video-steps → save as routine with `unmatched:true` steps. Cookies.txt lookup at `~/.ruby/cookies.txt` and `~/Library/Application Support/Ruby/cookies.txt`. | [Ruby-Windows/video_learner.py](Ruby-Windows/video_learner.py) |
| `agents/planner.py` | Calls /api/steps and parses response into `(steps, targets)`. | [Ruby-Windows/agents/planner.py](Ruby-Windows/agents/planner.py) |
| `agents/executor.py` | Full executor with: UIA-first matching, vision fallback (if setting enabled), LLM alias expansion on fast-miss, browser hybrid (vision describes, DOM locates), semantic-similarity guard, target-plausibility check, coord-staleness check, parallel speak+animate on non-intro steps. **Critical file for accuracy — do not simplify.** | [Ruby-Windows/agents/executor.py](Ruby-Windows/agents/executor.py) |
| `agents/critic.py` | Validates a step executed correctly (focus changed, elements appeared, etc.) and decides retry vs skip vs fail. | [Ruby-Windows/agents/critic.py](Ruby-Windows/agents/critic.py) |
| `agents/search.py` | Fallback to /api/search-steps + Tavily grounding for named web apps (LinkedIn, Gmail, ChatGPT). | [Ruby-Windows/agents/search.py](Ruby-Windows/agents/search.py) |
| `alias_cache.py`, `plan_cache.py`, `vision_cache.py` | Thread-safe disk caches at the paths in §3. | same-named files |
| `screenshot.py` / `screen_capture.py` | base64-encoded full-screen PNG for vision calls. Already portable — delegates to `platform_mac/screen_capture.py`. | [Ruby-Windows/screen_capture.py](Ruby-Windows/screen_capture.py) |
| `auth.py` | AuthClient: sign_in_email, sign_up_email (3-tuple return with needs_verification), verify_email_otp, resend_email_otp, forgot_password, reset_password, sign_in_oauth (browser handoff), load_session, sign_out. Stores refresh_token in keyring under service `ruby`. | [Ruby-Windows/auth.py](Ruby-Windows/auth.py) |
| `sync.py` | RoutineSync: pull_on_launch, push_on_write, outbox for offline writes. Wired to MemoryStore via a callback. | [Ruby-Windows/sync.py](Ruby-Windows/sync.py) |
| `settings.py` | See §3 for schema. `on_change(callback)` pattern for live-apply. | [Ruby-Windows/settings.py](Ruby-Windows/settings.py) |
| `app_detector.py` | Maps a foreground app's name/bundle-id to a normalized label (e.g. `com.microsoft.VSCode` → `VS Code`). | [Ruby-Windows/app_detector.py](Ruby-Windows/app_detector.py) — bundle IDs replace exe paths |
| `app.py` | The orchestrator. ~2500 lines. Wires everything together: QApplication startup, auth gate, main window creation, voice input loop, process_command routing, run_routine replay loop, start_recording/finish_recording, start_video_learning, browser bridge startup, mid-nav detection for browser apps, session distillation on shutdown. | [Ruby-Windows/app.py](Ruby-Windows/app.py) — read every function, reproduce every behavior |

---

## 6 — GUI parity (the same Wispr Flow aesthetic)

**Shared design tokens** — put in `Ruby-macOS/gui/theme.py`, identical to Windows:

```python
FONT_SERIF = '"DM Serif Display", Georgia, serif'
FONT_SANS = '"Inter", "SF Pro Text", sans-serif'

LIGHT = {
    "bg": "#F6F2EC", "surface": "#FFFFFF", "border": "#E8E2D8",
    "text": "#1C1A17", "text_muted": "#7A7268",
    "accent": "#7C3AED", "accent_bg": "#F3EEFF", "danger": "#DC2626",
}
DARK = {
    "bg": "#1C1A17", "surface": "#26231F", "border": "#2E2A25",
    "text": "#F5F1EA", "text_muted": "#8B8378",
    "accent": "#7C3AED", "accent_bg": "#2A1F4D", "danger": "#EF4444",
}
```

Bundle the exact same fonts from [Ruby-Windows/gui/fonts/](Ruby-Windows/gui/fonts/) — copy the `.ttf` files into `Ruby-macOS/gui/fonts/`. Load them at startup via `QFontDatabase.addApplicationFont`.

**Bundle the brand assets** from [Ruby-Windows/assests/](Ruby-Windows/assests/) (note the typo in the folder name — preserve it so both trees match): `Icon-iOS-Dark-1024x1024@1x.png` and `logo-1.svg`. Wire them via `gui/assets.py` the same way Windows does — `get_app_icon()`, `get_logo_pixmap(size)`, `get_google_icon(size)`, `get_eye_icon(open, size)`, `get_auth_hero_pixmap(w, h)` (or use the animated widget in `gui/auth/hero_animated.py`).

**Screens to reproduce (exact behavior + layout):**

### Auth window ([Ruby-Windows/gui/auth/auth_window.py](Ruby-Windows/gui/auth/auth_window.py))

- Split 6:5 columns. Left cream bg with form, right dark gradient with animated hero.
- Logo row: 36px SVG glyph + "Ruby" wordmark (serif, 22px, bold).
- Headline: "Let's get you started" (signin) / "Create your account" (signup). Serif 28px, padding `4px 0 6px 0`, `setMinimumHeight(50)`, `setIndent(0)`, `setContentsMargins(0,0,0,0)`. These are load-bearing — without them the serif font clips.
- Email field, Password field (with eye toggle — see `gui/auth/password_input.py`), Confirm password (hidden in signin).
- "Forgot password?" link right-aligned (signin only).
- Primary button (Sign in / Create account), dark bg.
- "or" divider.
- "Continue with Google" button with 22px Google G icon (inline four-color SVG — see assets.py).
- Toggle link centered under Google button.
- ToS footer centered under toggle link.
- Right column: "Just speak, and get things done." serif headline, animated hero (`AnimatedAuthHero` from `gui/auth/hero_animated.py`), subtitle, 4-dot carousel placeholder.
- Worker threads for auth calls — use `QThread` so the UI stays responsive.

Stages inside the left column (swap via `QStackedWidget`):
- `[0]` main form
- `[1]` `OtpScreen` — 6 single-digit boxes, auto-advance, paste-aware, backspace-jumps-back, 30s resend cooldown
- `[2]` `ForgotPasswordScreen` — two-stage (email → otp+new-password)

### Main window ([Ruby-Windows/gui/main_window.py](Ruby-Windows/gui/main_window.py))

- Window title "Ruby", 1040×680 default, 860×580 minimum, `setWindowIcon(get_app_icon())`.
- Horizontal split: sidebar (220px fixed) + content stack.
- Sidebar top: logo row (SVG + "Ruby" text, 36px glyph).
- Sidebar (when signed in): avatar chip with user's initial + email.
- Nav items: Home, Routines, Learn, Settings (opens modal, not a stack page), Help. Active item has a small purple dot.
- Status row (muted text): "○ Say 'Ruby' to start" / "● Active — speak any command" / "○ Mic muted — click Unmute to resume".
- Bottom buttons: `▶ Start` / `■ Stop` row, then **mute button** (`🎙 Mute mic` / `🔇 Unmute mic`) visible ONLY while session is active.
- `closeEvent` → plain `event.accept() + QApplication.instance().quit()`. There is NO system tray — do not add one.

Content stack pages:
- **Home** — serif hero "Hey, get back into the flow" + dark hero card with "Speak. Ruby remembers." + stat card (routines count / total plays) + TODAY section listing 5 most recent routines.
- **Routines** — search bar + single white card with all routines as rows with thin dividers. Each row has name, app, plays count, and buttons (▶ Play, ✏ Rename, 🗑 Delete, right-click menu for Re-record). NEVER display step count or step internals — that's a hard rule from the Windows build (pipeline hidden by design).
- **Learn** — serif "Learn from a tutorial video" + card with routine name field, URL field with Paste button, Start learning button, tips card. Subscribe to `routines_changed` signal so the status flips to "Routine saved" when the video-learner finishes.
- **Help** — two cards: **Voice commands** (list of 6 commands with mono-space) and **Browser extension** (install buttons for Chrome/Edge/Firefox + Safari-coming-soon + live-status indicator that polls `is_extension_alive()` every 5s). **Do NOT add a "What Ruby can't do" card** — it was removed.

### Settings modal ([Ruby-Windows/gui/settings_modal.py](Ruby-Windows/gui/settings_modal.py))

Vertical form with sections: Voice (mic sensitivity sliders, TTS voice dropdown, TTS speed), Guidance (click radius, text-input advance, vision fallback toggle, browser context toggle), Appearance (light/dark toggle), Account (email + sign out + wipe all data). Each card: white bg, 1px border, 16px radius. Changes apply live (all settings read from `settings.get()` on every tick in the consuming code).

### Other dialogs

- `NameDialog` — rename prompt with dictation mic button (routes voice transcript into the input field by setting a `dictation_active` flag on `VoiceInputManager`).
- `BrowserExtensionDialog` — when a browser command fires but the extension isn't detected, show this with Install buttons per browser. The detected browser's button is highlighted. Safari button disabled with "coming soon". "I've installed it" button re-checks.

### Signals

Create a Qt signal bus at `gui/signals.py`. Exact signal names (Windows uses these — don't rename):

```python
class SignalBus(QObject):
    routine_saved = Signal(str)
    routine_deleted = Signal(str)
    routine_renamed = Signal(str, str)
    routines_changed = Signal()   # catch-all
    ask_rename_routine = Signal(str)  # post-recording / post-video prompt
    status_changed = Signal(str)      # sidebar status line
```

All cross-thread communication goes through the bus — Qt auto-marshals onto the UI thread.

---

## 7 — The pipeline (replay + recording + learning)

### Live guidance flow (user says *"Ruby, how do I add a table in Word"*)

1. `voice_input._listen_loop` hears wake word → transcribes command via /api/transcribe.
2. `process_command(transcript)` in `app.py`:
   - Calls /api/parse-command → `{intent: "guide", target: "add a table"}`.
   - Detects foreground app via `platform_mac.window.get_foreground_app()`.
   - If app is a browser AND target contains a web-context keyword ("this page", etc.) AND `is_extension_alive()` is False → raise `BrowserExtensionDialog` instead of calling the planner.
   - Scans UI: `platform_mac.ui_scan.get_all_elements(current_app)`. Retry once after 0.8s if `< 30` elements.
   - Checks `plan_cache.get(app, task)` — cache hit returns steps instantly.
   - Otherwise calls /api/steps with `ui_element_names` = filtered scan labels, plus optional screenshot, plus browser `current_url` + `page_title`.
   - If planner returns empty or weak → calls /api/search-steps as fallback.
   - For named web apps (LinkedIn/Gmail/ChatGPT), always call /api/search-web with domain filter, pass results as `web_context` to a second /api/steps call to ground the plan in current docs.
   - Loading pulse via `overlay.show_loading("Locating: ...")` at the top of each step.
3. `run_step_with_critic(step_idx)`:
   - Speak step text (parallel thread) while animating cursor (`overlay.animate_to`).
   - Resolve target via `find_element_by_name(target_name, ui_elements, strict=False, backend, app_name, context)`.
   - If miss → try dynamic aliases via /api/target-aliases (cached forever in alias_cache).
   - If still miss AND `settings.get("vision_fallback_enabled")` → screenshot + /api/vision → re-match.
   - For browser apps specifically: call /api/describe-elements with top 8 steps at once → each description re-matched against the live DOM scan, not stored as coords (avoids coord drift across screen sizes).
   - Block vision from hallucinating title-bar coords (reject y<50 for non-browser apps).
   - Snap vision-returned coords to nearest clickable UIA element within 60px radius.
   - `step_watcher.wait_for_step_complete(...)` blocks until user actually clicks / types / focus changes.
   - Advance to next step.
4. On completion → `voice_output.speak("Done")`, hide overlay, distill session into knowledge_base.

### Recording flow (user says *"Ruby, record my export routine"*)

1. `start_recording("export routine")` — sets `recording_active=True`, stores current app.
2. Every left-mouse-up from the shared input hook → `recorder.record_click(xy)`:
   - Re-scan UI.
   - Find element whose center is closest to xy within 30px.
   - Append `{label, x: clicked_xy_x, y: clicked_xy_y, action: "click", window_title}`. **Store actual click coords, not element center** — this is the safety fallback if the label rename breaks on replay.
3. User says "stop recording" → `finish_recording()` saves routine, emits `ask_rename_routine` signal.
4. App speaks *"I saved your routine. Is 'export routine' a good name or should I rename it?"* — next utterance routes through a pending-rename state: "keep/good/yes" dismisses, "rename" opens `NameDialog`.

### Replay flow (user says *"Ruby, do my export routine"*)

1. `run_routine(name)` — loads from memory, uses the SAME `run_step_with_critic` loop as live guidance, but with `strict_match=True` if `steps[0].get("unmatched")` is False (recorded routines are trusted; video-learned routines are always strict-matched by label).
2. `bring_app_to_foreground(app_name)` first.
3. Replay each step.

### Video learning flow (user says *"Ruby, watch this tutorial and save as my export flow"*, URL in clipboard)

1. `start_video_learning(name, url)` in a daemon thread.
2. yt-dlp downloads audio-only (`bestaudio`, m4a).
3. Post to /api/transcribe → full transcript.
4. Post to /api/video-steps → ordered step list.
5. Save as routine with every step `{label, x:0, y:0, action:"click", unmatched:true}`.
6. Emit `ask_rename_routine` signal — same keep/rename prompt as recording.
7. Replay via `run_routine` re-resolves each `unmatched` step's label against the live UI.

---

## 8 — macOS permissions

First run triggers four permission prompts. Handle each gracefully — detect if denied, show a Home-tab banner deep-linking to the correct pane. Don't crash; degrade.

| Permission | What for | Where user enables it |
|---|---|---|
| **Accessibility** | AXUIElement reads, window activation | System Settings → Privacy & Security → Accessibility |
| **Input Monitoring** | CGEventTap (step detection, click recording) | System Settings → Privacy & Security → Input Monitoring |
| **Screen Recording** | `ImageGrab.grab()` for vision fallback | System Settings → Privacy & Security → Screen Recording |
| **Microphone** | `sounddevice` voice input | System Settings → Privacy & Security → Microphone |

Detect at startup:
- Accessibility: `AXIsProcessTrustedWithOptions({kAXTrustedCheckOptionPrompt: True})`
- Input Monitoring: try to create a tap; if it returns `None`, permission missing.
- Screen Recording: `CGPreflightScreenCaptureAccess()` → if False, call `CGRequestScreenCaptureAccess()`.
- Microphone: `AVCaptureDevice.requestAccessForMediaType_completionHandler_(AVMediaTypeAudio, ...)` or just try opening `sounddevice.InputStream` and catch the error.

After granting any of the first three, **macOS may require Ruby to restart** — Apple caches the trust decision at process start. Surface this clearly in the banner.

---

## 9 — Build phases (stop after each, verify, then move on)

**Phase 1 — boot + env (Day 1):**
1. Create `Ruby-macOS/` at repo root.
2. Write `requirements.txt` per §1.
3. Create venv, install deps.
4. Write `settings.py` (§3), `memory.py` (match [Ruby-Windows/memory.py](Ruby-Windows/memory.py) API), `backend_client.py`, `alias_cache.py`, `plan_cache.py`, `vision_cache.py`.
5. Verify: `python -c "from memory import MemoryStore; m=MemoryStore(); print(m.list_routines())"` → `[]`. File exists at `~/Library/Application Support/Ruby/knowledge_base.json`.

**Phase 2 — voice loop (Day 1-2):**
1. Write `voice_input.py`, `voice_output.py`.
2. Smoke test: `python -c "from voice_output import VoiceOutputManager; VoiceOutputManager().speak('Hello from Ruby')"` plays audio.
3. `voice_input` test: run a tiny loop script, say "Ruby, hello" → should print transcript.

**Phase 3 — UI scan + input hook (Day 2-3):**
1. Write `platform_mac/ui_scan.py`, `platform_mac/input_hook.py`, `platform_mac/window.py`, `platform_mac/screen_capture.py`.
2. Grant Accessibility + Input Monitoring when prompted.
3. Verify: open TextEdit, run `print(get_all_elements("TextEdit"))` → should return 50-300 elements. Click somewhere → `get_shared_hook().last_click_xy` should reflect it.
4. `find_element_by_name("File", elems)` → returns the File menu element.

**Phase 4 — recorder + replay without GUI (Day 3-4):**
1. Write `recorder.py`, `step_watcher.py`, `overlay.py` (start with Qt overlay).
2. Write `agents/planner.py`, `agents/critic.py`, `agents/executor.py`, `agents/search.py`.
3. Write a minimal CLI: `python -m ruby_cli record test-routine` → record 3 clicks → save → `python -m ruby_cli replay test-routine` → cursor animates to each.
4. Accuracy target: ≥95% replay on TextEdit, Pages, Safari.

**Phase 5 — full orchestrator (Day 4-5):**
1. Write `app.py` (main event loop, process_command, run_routine, run_step_with_critic, start_recording, start_video_learning, all the dispatch).
2. Wire browser_bridge as a separate thread at startup.
3. Voice end-to-end: "Ruby, record my test routine" → click 3 things → "stop recording" → rename prompt speaks → say "good" → "Ruby, do my test routine" → watch replay.

**Phase 6 — GUI (Day 5-7):**
1. Write `gui/theme.py`, `gui/assets.py`, `gui/signals.py`.
2. Build auth stack: `auth_window.py`, `otp_screen.py`, `password_input.py`, `forgot_password.py`, `hero_animated.py`.
3. Build main window: `main_window.py`, `routine_card.py`, `learn_tab.py`, `name_dialog.py`, `settings_modal.py`, `dialogs/browser_ext_dialog.py`.
4. Wire `app.py` to launch the auth window first, hand off to main window on `signed_in` signal.

**Phase 7 — cloud sync + OAuth (Day 7-8):**
1. Write `auth.py` with keyring-backed refresh-token storage.
2. Write `sync.py` with pull-on-launch + push-on-write + outbox.
3. Verify: sign up via email on mac, then on Windows → Windows pulls the mac-created routine.

**Phase 8 — video learning (Day 8-9):**
1. Write `video_learner.py`.
2. End-to-end test: copy a 2-min Word tutorial YouTube URL, say "Ruby watch this and save as test-vid" → wait 60-180s → routine saved → replay succeeds.

**Phase 9 — packaging (Day 9-10):**
1. `pyinstaller --windowed --name Ruby --icon assests/icon.icns app.py` (convert PNG to `.icns` via `iconutil`).
2. Code-sign with your Developer ID: `codesign --deep --force --sign "Developer ID Application: ..." dist/Ruby.app`.
3. Notarize: `xcrun notarytool submit Ruby.dmg --apple-id ... --keychain-profile ...` then `xcrun stapler staple Ruby.dmg`.
4. Verify: `spctl --assess --type execute dist/Ruby.app` → `accepted`.

---

## 10 — Things that MUST match Windows (parity checklist)

Claude Code: after each phase, verify this list. If any box is ❌, fix before moving on.

- [ ] Wake-word regex is exactly `\b(ruby|hey ruby)\b`, case-insensitive.
- [ ] `knowledge_base.json` schema identical to Windows (see §3). Win-saved file must load on mac.
- [ ] `settings.json` schema identical. Keys match one-for-one.
- [ ] Keyring service name is `ruby` (not `halo`, not `Ruby`, not `ruby-macos`).
- [ ] Data dir is `~/Library/Application Support/Ruby/` via `platformdirs.user_data_dir("Ruby","Ruby")`.
- [ ] `find_element_by_name` implements the exact algorithm in [Ruby-Windows/ui_elements.py](Ruby-Windows/ui_elements.py) including the colon penalty, `_real_words` filter, and clickable ranking.
- [ ] Browser hybrid: vision describes, DOM locates (do NOT use vision coords on browser steps).
- [ ] Cache gate: `confidence > 0.85 AND cached AND target_plausible AND cache_coords_valid` before trusting cached coordinates.
- [ ] Alias cache is checked BEFORE calling /api/target-aliases; endpoint is hit at most once per unique (app, target) ever.
- [ ] Loading pulse appears at top of every step transition via `overlay.show_loading(...)`, pulsing alpha via `200 + 50 * sin(phase)`.
- [ ] Cursor renders as a flat hot-pink (#FF1478) triangular arrow with a soft pink halo. No white outline, no gradients.
- [ ] Step pill is fully rounded, hot-pink, white text, with a 3-pass pink halo glow around it.
- [ ] `show_error(msg)` flips pill to red and auto-clears after 3s.
- [ ] Mute mic button in sidebar is hidden when session stopped; appears when Start clicked; flips label on toggle.
- [ ] Password fields have eye toggle.
- [ ] OTP screen has 6 boxes, paste distributes, backspace jumps back, auto-submits at 6/6.
- [ ] "Forgot password?" link visible ONLY in signin mode.
- [ ] Forgot-password flow surfaces the `oauth_only` reason (no email gets sent to OAuth-only accounts).
- [ ] Signin errors distinguish `no_account`, `wrong_password`, `oauth_only`, `unverified`.
- [ ] Unverified signin auto-pivots to the OTP screen.
- [ ] Help tab has exactly TWO cards: Voice commands + Browser extension. No "What Ruby can't do" card.
- [ ] NO tray icon code anywhere. `closeEvent` quits the app.
- [ ] Sidebar logo renders the `logo-1.svg` ink tightly cropped (the SVG's native viewBox has 80% empty padding — crop to `QRect(290, 283, 170, 210)`).
- [ ] Google button uses the inline 4-color G SVG from `gui/assets.py`, rendered 4× then smooth-scaled.

---

## 11 — Verification script (parity smoke test)

End-to-end test for the co-founder to run before declaring the port done. Every step must pass.

```
1.  Launch Ruby-macOS — AuthWindow appears with logo, headline, hero animation.
2.  Sign up `test@gmail.com` → OTP screen opens → Gmail receives code → enter → main window opens.
3.  Home tab shows "Hey, get back into the flow" + stat card (0 routines, 0 plays).
4.  Open TextEdit. Create a new doc. Type "Hello".
5.  Say "Ruby, record my test-bold routine".
6.  Bring TextEdit to front. Click Format menu → Font → Bold.
7.  Say "stop recording". Ruby speaks the rename prompt.
8.  Say "good". Routine saves. Card appears in Routines tab.
9.  Quit Ruby. Relaunch. Routine persists. Sign-in is skipped (cached session).
10. Say "Ruby, do my test-bold routine". Cursor animates to Format, waits. Click. Animates to Font, waits. Click. Animates to Bold. Click. Done.
11. Sign in on Windows with the same account → "test-bold" routine shows up (cloud sync works).
12. Open Safari. Say "Ruby, how do I send an email in Gmail". Planner returns steps → cursor animates → user clicks through.
13. Settings modal → change mic sensitivity slider → save → whisper a command → mic catches it now.
14. Settings → Appearance → Dark → entire app switches theme without restart.
15. Close window → app quits cleanly. Relaunch works.
16. Click Mute mic mid-session → status says "Mic muted" → say something → no transcription → click Unmute → transcription works again.
17. Sign out from the settings modal → AuthWindow reopens.
18. Click "Forgot password?" with an OAuth-only email → see "This account was created with Google" error (no email sent).
19. Click "Forgot password?" with a regular email → code arrives → reset succeeds → signed in with new password.
20. Paste a short YouTube tutorial URL in clipboard. Say "Ruby, watch this video and save as yt-test". Wait 60-180s. Routine saved. Replay works.
```

If all 20 pass, Ruby-macOS is at feature parity with Ruby-Windows v1.

---

## 12 — What to do when stuck

- **Code reference:** [Ruby-Windows/](Ruby-Windows/) is authoritative. Every behavior you see on Windows MUST exist on mac.
- **Changelog context:** read [CHANGES_FOR_MACOS.md](CHANGES_FOR_MACOS.md) (§1-55 shipped) and [CHANGES_FOR_MACOS_PART_2.md](CHANGES_FOR_MACOS_PART_2.md) (§56-73) for the evolution + rationale on every non-obvious design decision.
- **AX tree returns 0 elements:** permission not granted, or the target app has no AX tree (common for Electron). Expect ~70% accuracy on Electron apps — that's parity with Windows, not a bug.
- **CGEventTap silent:** Input Monitoring not granted. First grant requires an app restart.
- **Qt overlay doesn't cover menu bar:** switch that one window to NSWindow (Option A in §4).
- **Notarization fails:** make sure you signed with `--options runtime` and the entitlements file allows mic + accessibility.

---

## 13 — Licensing, secrets, dev setup

- `.env` in ruby-api stays on Vercel; do NOT commit locally.
- Supabase URL + anon key are public (baked into the client). Service-role key is ONLY on the backend.
- Your `RUBY_BACKEND_URL` on mac should point at `https://ruby-api.vercel.app` in production, `http://localhost:3000` in dev.

---

**End of brief.** Total expected build time: 7-10 days of focused work by Claude Code + co-founder verifying at each phase. Start with Phase 1.
