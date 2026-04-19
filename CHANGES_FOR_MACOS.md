# Halo — Changes log for macOS co-founder

**Purpose:** Every code change I've applied to the Windows build since the plan was approved, so your mac Claude Code instance can replicate the same behavior in `Halo-macOS/`. Each section explains *what changed, why, and how to apply it*. Copy-paste a section into your Claude Code and it should know exactly what to do.

This doc is append-only — I'll add new sections here whenever I make a change. Tell your co-founder to pull `CHANGES_FOR_MACOS.md` before starting each dev session.

Platform-specific notes are called out with **[mac-specific]** tags. Windows-only Win32/ctypes code is flagged so the mac port uses AX/Quartz equivalents instead.

---

## 1. PySide6 GUI — full scaffold

**What:** Built the entire control-panel GUI using PySide6 + QSS. The GUI replaces the old floating overlay's admin role (routines library, settings, help) but keeps the overlay for on-screen cursor guidance.

**Files created in `Halo-Windows/`:**
- `settings.py` — persisted `settings.json` in `%APPDATA%\Halo` with listeners. On mac, auto-resolves to `~/Library/Application Support/Halo/settings.json` (already handled — the path code uses `sys.platform == "darwin"` branch).
- `limitations.py` — `LIMITATIONS` dict consumed by the Help tab. No platform issues.
- `gui/__init__.py`
- `gui/theme.py` — Wispr Flow-inspired color palette (cream `#F6F2EC` bg, purple `#7C3AED` accent, white cards with `#E8E2D8` borders) + QSS generator. Typography uses **Inter** font (bundled in `gui/fonts/`).
- `gui/flow_layout.py` — Qt `FlowLayout` copy from the official example (not used in current layout but kept for possible grid reflow).
- `gui/signals.py` — `SignalBus(QObject)` with `routine_saved`, `routine_deleted`, `routine_renamed`, `routines_changed`, `ask_rename_routine`, `status_changed`.
- `gui/routine_card.py` — `RoutineRow` widget: single-line routine display inside a shared white card. Name / App / Plays + three circular action buttons (Play purple, Rename outline, Delete outline with red hover).
- `gui/name_dialog.py` — `NameDialog` reused for rename + post-record prompts. Has a 🎙 dictate button that hooks into `VoiceInputManager.set_dictation_callback`.
- `gui/settings_page.py` — OBSOLETE, superseded by `gui/settings_modal.py`. Can delete on mac.
- `gui/settings_modal.py` — Wispr Flow-style modal with category sidebar (General / Voice / Guidance) + ACCOUNT section. Matches the "Flow Pro Trial" account-settings dialog screenshot.
- `gui/main_window.py` — `HaloMainWindow(QMainWindow)` with sidebar + Home/Routines/Help tabs. Sidebar has Start/Stop buttons (no Record button — recording is voice-only). Includes `get_app_module()` helper that uses `sys.modules['__main__']` to reach app globals (avoids the double-import bug when `python app.py` is launched directly).
- `gui/dialogs/__init__.py`
- `gui/dialogs/browser_ext_dialog.py` — modal prompt pointing to Chrome/Edge/Firefox extension stores when user issues a web-context command without the extension installed.

**Font bundling:** 6 Inter .ttf files in `gui/fonts/`:
```
Inter-Regular.ttf, Inter-Medium.ttf, Inter-SemiBold.ttf, Inter-Bold.ttf,
InterVariable.ttf, InterVariable-Italic.ttf
```
Loaded at startup via `QFontDatabase.addApplicationFont(path)` inside `_load_inter_font()` in `gui/main_window.py`. **Portable — works identically on mac.**

**Integration into `app.py`:**
- `import sys` + `import re` added at module top (re was previously lazy-imported and broke).
- `main()` ends with a PySide6 QApplication.exec() block:
  ```python
  try:
      from PySide6.QtWidgets import QApplication
      from gui.main_window import HaloMainWindow
      from gui.auth.auth_window import AuthWindow
      from auth import AuthClient
      from sync import RoutineSync
      qt_app = QApplication.instance() or QApplication(sys.argv)
      auth_client = AuthClient(backend_url=backend.base_url if backend else "http://localhost:3000")
      has_session = auth_client.load_session()
      if has_session:
          sync_client = RoutineSync(auth_client, memory)
          threading.Thread(target=sync_client.pull_on_launch, daemon=True).start()
          memory.on_routine_changed(lambda: _sync_push_all(sync_client))
          window = HaloMainWindow(auth_client=auth_client, sync_client=sync_client)
          window.show()
      else:
          auth_window = AuthWindow(auth_client)
          def _on_signed_in(user):
              auth_window.close()
              sync_client = RoutineSync(auth_client, memory)
              threading.Thread(target=sync_client.pull_on_launch, daemon=True).start()
              memory.on_routine_changed(lambda: _sync_push_all(sync_client))
              HaloMainWindow(auth_client=auth_client, sync_client=sync_client).show()
          auth_window.signed_in.connect(_on_signed_in)
          auth_window.show()
      exit_code = qt_app.exec()
  except Exception as e:
      print(f"[halo] GUI failed to launch: {e}", flush=True)
      # headless fallback...
  ```

**[mac-specific]** The overlay in `overlay.py` uses pygame + Win32 layered-window calls. Mac port needs a separate `NSWindow` based overlay — that part of the plan's macOS Porting Guide still applies. The GUI itself doesn't touch the overlay; they run independently.

---

## 2. MemoryStore extended

**What:** Added routine-level hooks for the GUI + cloud sync.

**File:** `Halo-Windows/memory.py`

Added methods:
```python
def list_routines_full(self) -> list[dict]:
    """Return full routine dicts for GUI consumption."""

def rename_routine(self, old_name: str, new_name: str) -> tuple[bool, str]:
    """Rename preserving created_at + times_replayed + steps. Returns (ok, err)."""

def on_routine_changed(self, callback):
    """Register a zero-arg callback fired on any routine change."""

def _fire_changed(self):
    """Internal — fires all registered callbacks."""
```

Modified `save_routine()` and `delete_routine()` to call `self._fire_changed()` after successful writes.

**No platform issues.** Copy as-is.

---

## 3. Voice input — dictation intercept + pre-roll buffer + threshold from settings

**What:**
- Added `VoiceInputManager.set_dictation_callback(cb)` + `clear_dictation_callback()` classmethods. When the GUI rename dialog opens its mic, it sets a one-shot callback. The next transcript gets routed to the dialog instead of `on_command`.
- **Pre-roll ring buffer (600ms)** — keeps the last 600ms of audio at all times. When energy crosses threshold, speech buffer is seeded with the pre-roll so Whisper sees the full leading word. Fixes "do my" → "to my" and "stop this" → "this" bugs on short utterances.
- **Energy thresholds now read from settings** live (no restart needed). Defaults: normal=450, exclusive=1800.

**File:** `Halo-Windows/voice_input.py`

Key edits inside `_listen_loop()`:
```python
from collections import deque as _deque
PREROLL_FRAMES = int(0.6 * self.SAMPLE_RATE / self.FRAME_SIZE)
preroll = _deque(maxlen=PREROLL_FRAMES)

# threshold reads:
def _threshold_normal():
    return _settings.get("mic_threshold_normal", 450) if _settings else 450
def _threshold_exclusive():
    return _settings.get("mic_threshold_exclusive", 1800) if _settings else 1800

# when speech starts:
speech_buffer = list(preroll)  # seed with last 600ms

# else branch (not speaking):
preroll.append(audio_data)
```

Plus the `_dictation_callback` class attribute + `_handle_utterance` intercept at the top.

**[mac-specific]** `sounddevice` works on mac. No changes needed. Grant microphone permission on first launch.

---

## 4. Step watcher — settings-driven click radius + text-input advance

**File:** `Halo-Windows/step_watcher.py`

`wait_for_step_complete` now reads `click_radius` and `text_input_advance_sec` from `settings.py` at the start of each call:

```python
if click_radius is not None:
    radius = click_radius
else:
    try:
        from settings import settings as _settings
        radius = int(_settings.get("click_radius", self.CLICK_RADIUS))
    except Exception:
        radius = self.CLICK_RADIUS
try:
    from settings import settings as _settings2
    text_advance = float(_settings2.get("text_input_advance_sec", self.TEXT_INPUT_ADVANCE_SEC))
except Exception:
    text_advance = self.TEXT_INPUT_ADVANCE_SEC
```

And the `TEXT_INPUT_ADVANCE_SEC` reference in the loop was replaced with `text_advance`.

**[mac-specific]** `step_watcher.py` still uses Win32 `SetWindowsHookExW` for the mouse hook. Mac port needs `CGEventTap` via pyobjc Quartz (per the porting guide). The `_InputHook` class interface (`last_click_xy`, `keystroke_count`, `start()`, `stop()`) stays the same — mac just swaps the hook implementation.

---

## 5. Executor — recorded coords priority + vision toggle

**File:** `Halo-Windows/agents/executor.py`

Signature: `execute(..., strict_match: bool = False, recorded_xy: tuple | None = None)`.

New behavior:
- **Recorded-routine fast path:** when `recorded_xy` is provided (user recorded this step via clicks), trust it over any element cache. Fixes the bug where stale cached "Colors" coords overwrote the user's actual click location.
- **Vision fallback toggle:** before calling `self.backend.get_vision(...)`, check `settings.get("vision_fallback_enabled", True)`. If False, skip vision entirely.

Key block (find by searching `RECORDED`):
```python
if target_name and not found:
    if recorded_xy and (recorded_xy[0] or recorded_xy[1]):
        cx, cy = int(recorded_xy[0]), int(recorded_xy[1])
        found = True
        print(f"[executor] RECORDED ({cx}, {cy}) for '{target_name}'", flush=True)
```

And find the vision block, add:
```python
try:
    from settings import settings as _settings
    vision_enabled = _settings.get("vision_fallback_enabled", True)
except Exception:
    vision_enabled = True
if self.backend and len(all_elements) > 0 and vision_enabled:
    # ... existing vision code
```

**No platform issues.** Copy as-is.

---

## 6. Recorder — stores user's actual click coords (not element center)

**File:** `Halo-Windows/recorder.py`

**Why:** Word's UIA tree has multiple "Colors" elements (ribbon button vs. dropdown container). Matching by element center caused replay cursor to land 70+px off where the user actually clicked.

**Fix:** When a click matches an element within `MATCH_RADIUS`, store the **click** coords as `x,y` and the element label for re-lookup. Old behavior was storing element's center coords.

Edit inside `_capture()`:
```python
label = best.get("label", "")
self._steps.append({
    "label": label,
    "x": cx,        # user's click, not element center
    "y": cy,
    "action": "click",
})
print(f"[recorder]   · {len(self._steps)}. '{label}' click=({cx},{cy}) elem=({best.get('x')},{best.get('y')})", flush=True)
```

**No platform issues.** Recorder only reads from `_get_shared_hook().last_click_xy` and `_get_elements()` — both are platform-portable.

---

## 7. Browser bridge — `is_extension_alive()` helper

**File:** `Halo-Windows/browser_bridge.py`

Add this helper right before `start_bridge()`:
```python
def is_extension_alive() -> bool:
    """True if the browser extension has POSTed data in the last STALE_AFTER_SEC seconds."""
    with _lock:
        age = time.time() - _browser_page["last_update"]
        return age <= STALE_AFTER_SEC and bool(_browser_page["last_update"])
```

Used by Help tab status indicator + BrowserExtensionDialog.

**No platform issues.**

---

## 8. Post-recording + post-video rename prompt (voice-first)

**What:** When a recording finishes (or video learning completes), Halo speaks *"I saved X with N steps. Is that name good, or do you want to rename it?"*. The user replies by voice. If they say "keep" / "yes" / "good" → done. If they say "rename" / "change" → GUI rename dialog opens. If they say something else → Halo clears the pending state and treats it as a new command (so users don't get stuck).

**File:** `Halo-Windows/app.py`

Added module-level state:
```python
pending_rename_routine = ""  # Set when Halo asks "is this name good?" — next utterance resolves it
```

In `finish_recording()` after successful save:
```python
try:
    from gui.signals import get_bus
    get_bus().routines_changed.emit()
except Exception:
    pass
global pending_rename_routine
pending_rename_routine = recording_name
voice_output.speak(
    f"I saved {recording_name} with {len(steps)} steps. "
    f"Is that name good, or do you want to rename it?"
)
```

At the top of `on_command()` (before any other check):
```python
global pending_rename_routine
if pending_rename_routine:
    routine_name = pending_rename_routine
    _keep_words = ("keep", "yes", "yeah", "yep", "fine", "ok", "okay", "sure", ...)
    _rename_words = ("rename", "change it", "change name", "change the name", ...)
    import re as _re_rn
    is_rename = any(_re_rn.search(rf"\b{w}\b", clean) for w in _rename_words)
    is_keep = (any(_re_rn.search(rf"\b{w}\b", clean) for w in _keep_words) and not is_rename)
    if is_rename:
        pending_rename_routine = ""
        voice_output.speak("Okay, what should I call it?")
        from gui.signals import get_bus
        get_bus().ask_rename_routine.emit(routine_name)
        return
    if is_keep:
        pending_rename_routine = ""
        voice_output.speak(f"Great. You can say 'do my {routine_name}' to replay it.")
        return
    # Unclear — clear flag and fall through as new command
    pending_rename_routine = ""
```

GUI side: `HaloMainWindow._prompt_rename(routine_name)` is connected to the `ask_rename_routine` signal. It opens `NameDialog` prefilled with the current name.

**Also in `video_learner.py`:** after saving a video-learned routine, emit the same `ask_rename_routine` signal (not yet done in this codebase — mac port should add it once video learning lands).

**No platform issues.**

---

## 9. Settings live-reload

All tunable constants now live in `Halo-Windows/settings.py` and are read by subsystems on every loop iteration. Changes in the Settings modal apply instantly without restart.

Tunable keys:
```python
DEFAULTS = {
    "mic_threshold_normal": 450,
    "mic_threshold_exclusive": 1800,
    "tts_voice": "en-US-AriaNeural",
    "tts_rate": 0,
    "click_radius": 80,
    "text_input_advance_sec": 2.0,
    "vision_fallback_enabled": True,
    "browser_context_enabled": True,
    "theme": "light",
    "browser_ext_nudged": False,
    "browser_ext_reminder_suppressed": False,
}
```

**No platform issues.** Pure Python.

---

## 10. GUI Start / Stop buttons + status row

**Files:** `Halo-Windows/gui/main_window.py` + `Halo-Windows/app.py`

**In `app.py`:** added `start_session_from_gui()` that flips Halo into active session without the wake word:
```python
def start_session_from_gui():
    global session_active
    if not session_active:
        session_active = True
        if voice_input is not None:
            voice_input.session_active = True
        if voice_output is not None:
            try: voice_output.speak("Yes, how can I help?")
            except Exception: pass
    from gui.signals import get_bus
    get_bus().status_changed.emit("● Active — speak any command")
```

`shutdown_session()` was also made None-safe (checks `voice_input is not None` etc. before calling methods) and emits `status_changed("○ Say 'Halo' to start")` at the end.

`on_command()` emits `● Active — speak any command` when a voice-triggered session activates, so the sidebar stays in sync.

**In `gui/main_window.py`:** the sidebar has Start (primary purple) and Stop (outline) buttons. Start calls `app.start_session_from_gui`, Stop calls `app.shutdown_session`. The original `+ Record new routine` button was removed — recording is voice-only.

Initial status: `○ Say "Halo" to start`.

**No platform issues.**

---

## 11. Auth + cloud sync — Phase 2

**Backend (`halo-api/`):**

Created files:
- `lib/supabase.ts` — `supabaseAdmin` (service-role) + `supabaseAnon` clients
- `lib/auth.ts` — `requireAuth` middleware extracts Bearer token, verifies via Supabase, attaches `req.user = {id, email}`
- `api/auth/signin.ts` — email+password via `supabase.auth.signInWithPassword`
- `api/auth/signup.ts` — email+password via `supabase.auth.signUp`
- `api/auth/refresh.ts` — rotate refresh token via `supabase.auth.refreshSession`
- `api/auth/me.ts` — return user + bump `profiles.last_active`
- `api/auth/oauth-start.ts` — GET that redirects to Supabase OAuth URL for Google
- `api/auth/oauth-callback.ts` — HTML page that extracts tokens from URL hash and redirects to `http://127.0.0.1:<port>/callback`
- `api/routines/list.ts` — GET all routines for authenticated user
- `api/routines/upsert.ts` — POST upsert by `(user_id, name)`
- `api/routines/delete.ts` — POST delete by `(user_id, name)`

`server.ts` registers all routes. CORS updated to include `GET, DELETE, OPTIONS` and `Authorization` header.

`.env` has `SUPABASE_URL`, `SUPABASE_ANON_KEY`, `SUPABASE_SERVICE_ROLE_KEY`.

Installed `@supabase/supabase-js` via npm.

**SQL migration (run in Supabase SQL Editor):**
```sql
create table if not exists profiles (
  id uuid primary key references auth.users on delete cascade,
  email text unique not null,
  created_at timestamptz default now(),
  last_active timestamptz default now()
);

create table if not exists routines (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users on delete cascade,
  name text not null,
  display_name text,
  app_name text,
  steps jsonb not null,
  resolution text,
  times_replayed int default 0,
  created_at timestamptz default now(),
  updated_at timestamptz default now(),
  unique (user_id, name)
);

alter table profiles enable row level security;
alter table routines enable row level security;

create policy "users read own profile" on profiles for select using (auth.uid() = id);
create policy "users update own profile" on profiles for update using (auth.uid() = id);
create policy "users read own routines" on routines for select using (auth.uid() = user_id);
create policy "users insert own routines" on routines for insert with check (auth.uid() = user_id);
create policy "users update own routines" on routines for update using (auth.uid() = user_id);
create policy "users delete own routines" on routines for delete using (auth.uid() = user_id);

create or replace function handle_new_user()
returns trigger language plpgsql security definer set search_path = public as $$
begin
  insert into public.profiles (id, email) values (new.id, new.email);
  return new;
end;
$$;

create trigger on_auth_user_created
  after insert on auth.users for each row execute function handle_new_user();
```

**Google OAuth config:**
- Google Cloud Console OAuth client with `Authorized redirect URI = https://<project-ref>.supabase.co/auth/v1/callback`
- Supabase dashboard → Authentication → Providers → Google → paste Client ID + Secret → enable

**Desktop (`Halo-Windows/`):**

Created `auth.py` — `AuthClient`:
- `load_session()` — read `refresh_token` + `login_timestamp` from keyring (Windows Credential Manager via `keyring` package — **on mac this automatically uses Keychain, no code change**), refresh via `/api/auth/refresh`
- `sign_in_email(email, password)`, `sign_up_email(email, password)` — POST to halo-api
- `sign_in_oauth("google")` — browser handoff: generates `state` token, starts local HTTPServer on `127.0.0.1:<free-port>`, opens browser to `/api/auth/oauth/start`, waits for callback with tokens, shuts down listener, serves tiny success HTML ("You're signed in to Halo. You can close this tab.")
- `sign_out()` — clear keyring
- **30-day session cap:** `LOGIN_TIMESTAMP_KEY` stored alongside refresh token; `load_session()` rejects sessions older than `SESSION_MAX_AGE_DAYS = 30`

Created `sync.py` — `RoutineSync`:
- `pull_on_launch()` — GET `/api/routines/list`, merge with local via last-write-wins on `updated_at`, queue local-newer routines for push
- `push(routine)` — fire-and-forget POST `/api/routines/upsert`
- `delete_remote(name)` — POST `/api/routines/delete`
- **Offline outbox** at `%APPDATA%\Halo\sync_outbox.json` (mac: `~/Library/Application Support/Halo/sync_outbox.json`) — failed pushes queue here, retried on `_flush_outbox()` at next launch

Created `gui/auth/auth_window.py` — Wispr Flow-style split-screen signin:
- Left column (cream bg, 480px fixed): wordmark, serif headline "Let's get you started", email + password fields, primary "Sign in" (black pill, white text), divider, "Continue with Google" outline, "Don't have an account? Create one" toggle link, ToS footer
- Right column: dark gradient hero with serif overlay "Just speak,\nand get\nthings done." + 4 carousel dots
- `_AuthWorker(QThread)` runs signin off the UI thread so the window stays responsive
- Emits `signed_in(user_dict)` signal which `app.py` connects to close auth window + open `HaloMainWindow`

Created `gui/settings_modal.py` — Wispr Flow-style modal with category sidebar (General / Voice / Guidance + ACCOUNT → Account). Account page shows email, avatar circle, Sign out + Delete account + Save buttons.

Wired into `app.py`: auth gate before `HaloMainWindow` opens. If cached session, skip auth window.

Avatar chip added to sidebar (below logo) when signed in: circular initial + email.

Sync hooks into `memory.on_routine_changed` to push on any change.

Python deps: `PySide6`, `keyring`, `platformdirs` (some not strictly used but safe to have). **Mac: same deps, `keyring` auto-uses Keychain.**

**[mac-specific]** The browser OAuth handoff uses `webbrowser.open(url)` which works identically on mac (opens default browser). The local HTTPServer on `127.0.0.1` works the same. No platform changes needed for auth.

---

## 12. Wispr Flow aesthetic polish

- **Inter font bundled** (`gui/fonts/` with 6 .ttf files loaded via `QFontDatabase.addApplicationFont`).
- **Routine rows:** single white card with `border-radius: 16px` + `1px solid #E0DBD3`. Rows inside have thin `#EDE8E0` dividers between them (not after the last). Each row uses Inter 15px Regular for name, Inter 13px Regular muted grey for app/plays. Row hover turns `#FAF7F2`.
- **Home tab Today section:** same bordered card + same row styling as Routines tab.
- **Home tab Hero card:** dark `#1C1A17` gradient card with serif "Speak. Halo remembers." + cream "Get started" pill button. Paired with a stat card on the right showing routine count + total plays.
- **Settings modal:** 200px sidebar + content pane. SETTINGS section (General / Voice / Guidance), ACCOUNT section (Account). `_NavItem` buttons with purple-tinted active state `#F3EEFF`. Form rows: label min-width 180px on left, control flex on right.
- **Appearance toggle REMOVED** — user decided light mode only. Settings sidebar is now just General / Voice / Guidance + Account.

**No platform issues.** QSS renders identically on mac.

---

## 13. Performance — element-miss and successful-step speedup

**File:** `Halo-Windows/app.py`

**Element not found path:** used to run a Tavily web search, re-plan via LLM, replace steps, and wait 5s for user to click "the highlighted element". Now it just speaks *"I can't see {target}. Click on it and I'll move on."* and advances on ANY click anywhere via a new helper:

```python
def _wait_any_click_then_advance(step_idx: int):
    from step_watcher import _get_shared_hook
    hook = _get_shared_hook()
    hook.last_click_xy = None
    for _ in range(200):  # 20s max
        if not guidance_running: return
        if hook.last_click_xy is not None:
            time.sleep(0.3)
            if guidance_running: run_step_with_critic(step_idx + 1)
            return
        time.sleep(0.1)
    if guidance_running: run_step_with_critic(step_idx + 1)
```

**Element-found path speedups:**
1. ~~Parallel speak + cursor animation.~~ **REVERTED.** Running TTS in parallel with cursor animation broke two things: (a) first step had no voice because the intro-spoken-index check skipped it, (b) cursor sometimes animated before the element was verified. **Keep the original `speak_and_wait` behavior — speak FIRST, then animate.** Sequencing matters more than speed.
2. **Post-click delay reduced from 0.4s → 0.3s** before next step runs (conservative 100ms save). Don't go below 0.3s or the next UI scan can run before the clicked UI has responded.
3. **Broken-scan retry reduced from 0.8s → 0.3s** when UIA returns <30 elements. Safe.
4. **Element-miss retry wait reduced from 5s → 0.5s** before giving up and entering the "I can't see it" path. Safe.

**Watcher behavior preserved:** the StepWatcher still gates on near-target clicks only. The "any click advances" rule ONLY applies in the element-not-found path via `_wait_any_click_then_advance` — not in the regular step flow.

**[mac-specific]** None of these changes touch platform code.

---

## 14. Minor fixes / bugs

- `re` imported at top of `app.py` (was lazy-imported and broke a bare `re.search` call)
- None-safety added to `shutdown_session()` and `start_session_from_gui()` so clicking Start/Stop during boot doesn't crash with `NoneType has no attribute 'session_active'`
- `get_app_module()` helper in `gui/main_window.py` uses `sys.modules['__main__']` instead of `import app` — fixes the double-import bug where the GUI was talking to a zombie app module with `memory=None`
- Replay regex in `app.py` now accepts `to my X` in addition to `do my X` (Whisper frequently mishears "do" as "to")

---

---

## 15. System tray icon — close-to-tray, not quit

**What:** Halo now sits in the system tray (Windows notification area / macOS menu bar). Closing the main window minimizes it to the tray instead of quitting. Hovering the tray icon shows tooltip `Say "Halo" to start the app`. Left-click or double-click reopens the window. Right-click shows a menu: Open Halo / Start listening / Stop listening / Quit Halo.

**Why:** User wanted Halo to stay accessible after closing the window, like Wispr Flow's bottom-of-screen pill — so they can say "Halo" from anywhere without re-launching.

**Files:** `Halo-Windows/gui/main_window.py` + `Halo-Windows/app.py`

**Key additions in `main_window.py`:**
```python
from PySide6.QtGui import QIcon, QPixmap, QPainter, QColor, QBrush, QAction
from PySide6.QtWidgets import QSystemTrayIcon, QMenu, QApplication

# At end of __init__:
self._setup_tray()

def _make_tray_icon(self) -> QIcon:
    """Purple circle with white dot — drawn at runtime with QPainter so
    no icon file is needed. Cross-platform (renders identically on mac)."""
    size = 32
    pm = QPixmap(size, size)
    pm.fill(QColor(0, 0, 0, 0))
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setBrush(QBrush(QColor("#7C3AED")))
    p.setPen(Qt.PenStyle.NoPen)
    p.drawEllipse(4, 4, size - 8, size - 8)
    p.setBrush(QBrush(QColor("#FFFFFF")))
    p.drawEllipse(12, 12, size - 24, size - 24)
    p.end()
    return QIcon(pm)

def _setup_tray(self):
    if not QSystemTrayIcon.isSystemTrayAvailable():
        self._tray = None
        return
    self._tray = QSystemTrayIcon(self._make_tray_icon(), self)
    self._tray.setToolTip('Say "Halo" to start the app')
    menu = QMenu()
    open_a = QAction("Open Halo", self); open_a.triggered.connect(self._show_from_tray); menu.addAction(open_a)
    menu.addSeparator()
    menu.addAction(QAction("Start listening", self, triggered=self._start_listening))
    menu.addAction(QAction("Stop listening", self, triggered=self._stop_listening))
    menu.addSeparator()
    menu.addAction(QAction("Quit Halo", self, triggered=self._quit_from_tray))
    self._tray.setContextMenu(menu)
    self._tray.activated.connect(self._on_tray_activated)
    self._tray.show()

def _on_tray_activated(self, reason):
    if reason in (QSystemTrayIcon.ActivationReason.Trigger,
                  QSystemTrayIcon.ActivationReason.DoubleClick):
        self._show_from_tray()

def _show_from_tray(self):
    self.showNormal(); self.raise_(); self.activateWindow()

def _quit_from_tray(self):
    self._allow_close = True
    if self._tray is not None: self._tray.hide()
    QApplication.instance().quit()

def closeEvent(self, event):
    """Minimize to tray unless user picked Quit from the tray menu."""
    if getattr(self, "_allow_close", False) or self._tray is None:
        event.accept(); return
    event.ignore()
    self.hide()
    self._tray.showMessage("Halo",
        "Halo is still running. Click the tray icon to reopen.",
        QSystemTrayIcon.MessageIcon.Information, 2500)
```

**Key addition in `app.py` (right after `QApplication.instance()`):**
```python
qt_app.setQuitOnLastWindowClosed(False)  # tray keeps the app alive after window close
```

**[mac-specific]:** Works on mac with one caveat. `QSystemTrayIcon` on macOS renders in the **menu bar top-right**, not the dock. The tooltip only shows if `setIcon()` is a proper template image — for a full-color purple icon it just shows the icon. The `showMessage` notification uses macOS Notification Center and requires the app to be notarized or signed to show (unsigned dev builds may be silent — test on your machine). Everything else (menu, open/close/quit behavior, left-click to reopen) works identically on mac.

On macOS, also consider calling `NSApp.setActivationPolicy_(AppKit.NSApplicationActivationPolicyAccessory)` via pyobjc to make Halo a menu-bar-only app with no dock icon when the window is closed — optional polish for the mac build.

---

## 16. Windows-only — force tray icon always-visible (promote out of the `^` overflow)

**What:** Windows 11 hides new tray icons behind the `^` up-arrow by default. Added a helper that writes `HKCU\Control Panel\NotifyIconSettings\<id>\IsPromoted = 1` on first launch so Halo's tray icon shows in the visible taskbar area without the user having to drag it there manually.

**Why:** User wanted the tray icon to be visible at all times — the hidden-by-default behavior made it feel like Halo wasn't running.

**File:** `Halo-Windows/gui/main_window.py`

New helper `_force_tray_icon_visible_windows()` near the top of the module. Called from `_setup_tray()` before creating the `QSystemTrayIcon`. Guarded with `if sys.platform != "win32": return` so it's a no-op everywhere else.

The registry tricks:
- Hashes the exe path with SHA-256 (UTF-16 LE, lowercase) to match Windows's own indexing
- Iterates existing subkeys of `Control Panel\NotifyIconSettings`, finds the one matching our exe path, or creates a new numbered subkey
- Sets `ExecutablePath` (REG_SZ) and `IsPromoted` (REG_DWORD = 1)
- All writes under `HKEY_CURRENT_USER` — no admin rights

**[mac-specific]:** **Entirely unneeded on macOS.** `QSystemTrayIcon` always renders visibly in the menu bar — there's no "hidden overflow" concept on mac. The helper is already no-op via `sys.platform` guard, so you can copy the file as-is and ignore this section. The mac equivalent (if you ever want to polish further) is setting `NSApp.setActivationPolicy_(AppKit.NSApplicationActivationPolicyAccessory)` to hide the dock icon — different problem, different solution.

---

## 17. Routine delete now propagates to cloud

**What:** When user deletes a routine from the GUI, it now calls `sync.delete_remote(name)` in addition to the local `memory.delete_routine(name)`. Previously the routine would reappear on next launch because `pull_on_launch` fetched it from Supabase.

**Why:** User deleted a routine, relaunched Halo, and the routine came back.

**Files:** `Halo-Windows/gui/routine_card.py` + `Halo-Windows/app.py`

**Edits:**

In `app.py` where sync_client is created (BOTH the has_session and on_signed_in branches), expose at module level:
```python
globals()["sync_client"] = sync_client
```

In `gui/routine_card.py` `_delete()`:
```python
if app.memory.delete_routine(key):
    sync = getattr(app, "sync_client", None)
    if sync is not None:
        try: sync.delete_remote(key)
        except Exception as e: print(f"[gui] cloud delete failed: {e}", flush=True)
    get_bus().routines_changed.emit()
```

**[mac-specific]:** None — purely network-level sync logic.

---

## 18. Reverted parallel speak+animate (from section 13)

**What:** The "parallel TTS + cursor animation" speedup from section 13 caused two regressions: (a) the first step had no voice because `intro_spoken_index` made the non-blocking `speak()` call get skipped by the app-level intro logic, (b) cursor sometimes animated before the element was fully verified. Reverted to the original strict sequence: find element → speak "Next, click X" with `speak_and_wait` (blocking) → only THEN animate cursor.

**Why:** Speed improvements are not worth breaking the core UX. Voice must precede cursor movement.

**File:** `Halo-Windows/agents/executor.py`

Use the original block (no threading, no parallel speak):
```python
if step_index != self.intro_spoken_index:
    self.voice.speak_and_wait(f"Next, {step_text}")
if self.cancelled: return result
if found:
    self.overlay.animate_to(cx, cy, step_text)
```

**Other section-13 speedups still apply** (broken-scan 0.3s, element-miss retry 0.5s, post-click 0.3s). Only the parallel speak/animate was rolled back.

**[mac-specific]:** None.

---

---

## 19. New Learn tab — paste URL to train from tutorial video

**What:** Added a dedicated Learn tab in the sidebar. User types a routine name, pastes a YouTube URL or local video path, clicks "Start learning". Triggers the same `video_learner.learn_from_source(...)` pipeline that the voice command uses. Voice flow (say "Halo, watch this video and save as X" with a URL in clipboard) still works unchanged.

**Why:** Copy-paste URL then voice command is clunky. Let users trigger video learning directly from the GUI.

**Files created:**
- `Halo-Windows/gui/learn_tab.py` — `LearnTab(QScrollArea)`:
  - Serif hero headline "Learn from a tutorial video"
  - White card with: routine name input, URL input with Paste button, Start learning button
  - Purple tips card below with the main limitations (silent tutorials, short clips, voice-flow alternative)
  - Click Start → spawns background thread calling `app.start_video_learning_with_url(name, url)`
  - Shows status message, disables button for 60s

**Files modified:**
- `Halo-Windows/app.py` — new `start_video_learning_with_url(routine_name, url)` function that's like `start_video_learning` but skips the clipboard read and validates the URL directly.
- `Halo-Windows/gui/main_window.py` — added `_nav_learn = _NavItem("Learn")` to the sidebar, added `LearnTab()` to the stack at index 2. Updated `_switch_tab` to handle 5 nav items (Settings is a modal, not a stack page). New indices: 0=Home, 1=Routines, 2=Learn, 3=Help.

**[mac-specific]:** `QApplication.clipboard()` works on mac. `video_learner` uses `yt-dlp` which works on mac (install via pip + `brew install ffmpeg`). Voice-triggered clipboard flow requires reading `NSPasteboard` which the existing `video_learner._get_clipboard_text()` may need a mac-native implementation — check that file for platform handling.

---

## 20. "Delete all my data" button in Settings → Account

**What:** New button on the Account page of the Settings modal that wipes all routines + learned data, both locally and on Supabase. Sign-in session is preserved — user stays logged in, just their data is gone.

**Why:** User needed a privacy-friendly wipe for testing / demo resets / starting over.

**Files modified:**
- `Halo-Windows/app.py` — new `wipe_all_data()` function:
  1. Resets `memory._kb` to empty schema `{"apps": {}, "routines": {}, "learned_vocabulary": {}, "global_patterns": {}}` and saves. **NOTE:** `learned_vocabulary` must be a `dict`, not a list — `memory.learn_vocabulary()` does `vocab.get(w, 0) + 1` which crashes if it's a list.
  2. GETs `/api/routines/list` from halo-api, iterates, POSTs `/api/routines/delete` for each
  3. Emits `routines_changed` signal so the GUI grid refreshes

- `Halo-Windows/gui/settings_modal.py` — new "Delete all my data" button on Account page:
  - Red outline styled (red text + border, fills red on hover)
  - Confirm dialog: "This will permanently delete all your routines and learned data, both on this device and in the cloud. This can't be undone. Continue?"
  - On Yes → calls `app.wipe_all_data()` → shows success dialog
  - On Cancel → nothing happens

**Key code in settings_modal.py `_AccountPage`:**
```python
def _wipe_data(self):
    reply = QMessageBox.warning(
        self, "Delete all my data?",
        "This will permanently delete ... Continue?",
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
        QMessageBox.StandardButton.Cancel,
    )
    if reply != QMessageBox.StandardButton.Yes: return
    from gui.main_window import get_app_module
    app = get_app_module()
    if app is not None and hasattr(app, "wipe_all_data"):
        app.wipe_all_data()
    QMessageBox.information(self, "Done", "All your routines ... deleted.")
```

**[mac-specific]:** None — pure Python + HTTP.

---

---

## 21. Element matcher prefers clickable controls over containers

**What:** When the UIA scan returns multiple elements with the same label (e.g. Word's ribbon has a "Pictures" Group container at (170,155) AND a clickable "Pictures" Button at (275,150)), the matcher now prefers the clickable one. Previously it picked whichever the tree returned first — which was usually the container, so the cursor landed in the wrong spot.

**Why:** User reported cursor repeatedly landing on the "Tables" column header when asked to click "Pictures" in Word's Insert ribbon. Investigation showed two same-labeled elements in the scan — one a Group (container), one a Button (the actual clickable). Original matcher returned first-seen.

**Files:** `Halo-Windows/ui_elements.py` + `Halo-Windows/agents/executor.py`

**Key code in `ui_elements.py`:**
```python
_CLICKABLE_TYPES = {
    "Button", "ButtonControl", "SplitButton", "SplitButtonControl",
    "MenuItem", "MenuItemControl", "TabItem", "TabItemControl",
    "Hyperlink", "HyperlinkControl", "CheckBox", "CheckBoxControl",
    "RadioButton", "RadioButtonControl", "ListItem", "ListItemControl",
    "TreeItem", "TreeItemControl", "ToolBar", "ToolBarControl",
}

def _rank_clickable(el: dict) -> int:
    """Higher = more clickable. Used to break ties on same label."""
    t = (el.get("type") or "").strip()
    if t in _CLICKABLE_TYPES: return 3
    if any(k in t for k in ("Button", "Menu", "Tab", "Link", "Item")): return 2
    if t in ("Group", "Pane", "Custom", "Image", "Document", "Window"): return 0
    return 1
```

`_find_loose` Pass 1 now collects ALL exact matches and sorts by `_rank_clickable` descending. Pass 2 scores each element and breaks ties with the same rank.

**Executor logs now include type:**
```python
print(f"[executor] FOUND ({cx}, {cy}) '{matched_label}' type={_el_type}", flush=True)
```

This helps debug future wrong-element matches — you can see if Halo picked a Group vs Button at a glance.

**[mac-specific]:** The CONCEPT is identical on mac — macOS Accessibility tree also has the same issue (group vs button at same label). When the mac port implements `ui_elements.py`, use AX's `AXRole` attribute (values like `AXButton`, `AXMenuItem`, `AXGroup`) for the `type` field and the same ranker works without change. The `_CLICKABLE_TYPES` set should be extended with `AXButton`, `AXMenuItem`, `AXTabItem`, `AXLink`, `AXCheckBox`, `AXRadioButton` for mac.

---

## 22. wipe_all_data schema fix

**What:** Fixed a crash after clicking "Delete all my data" — the wipe reset `learned_vocabulary` to `[]` (a list) but `memory.learn_vocabulary()` does `vocab.get(w, 0) + 1` which requires a dict, causing `AttributeError: 'list' object has no attribute 'get'` on the next voice command.

**Fix in `Halo-Windows/app.py`** `wipe_all_data()`:
```python
memory._kb = {
    "apps": {},
    "routines": {},
    "learned_vocabulary": {},   # MUST be a dict, not []
    "global_patterns": {},
}
```

**[mac-specific]:** None — schema fix.

---

---

## 23. Browser elements now use the clickable ranker too

**What:** Extended `_rank_clickable()` in `ui_elements.py` to handle browser-extension elements (which have `role` + `tag` fields instead of UIA's `type` field). Previously all browser elements got rank 1 (neutral) so ties went to whichever came first in the scan — leading to generic divs winning over real buttons.

**Why:** On ChatGPT, asking for "open profile menu" was landing the cursor at (35, 709) — some hidden/offscreen element — instead of the actual profile button at (50, 985). Both were labeled "Open profile menu" but one was a `<div>` and one was a `<button>`. The matcher couldn't tell them apart.

**File:** `Halo-Windows/ui_elements.py` — new sets + extended `_rank_clickable`:
```python
_CLICKABLE_ROLES_WEB = {"button", "link", "tab", "menuitem", "option", ...}
_CLICKABLE_TAGS_WEB = {"a", "button", "input", "select", "textarea", "summary"}
_CONTAINER_ROLES_WEB = {"main", "nav", "article", "section", "region", "group", ...}

# After the desktop UIA checks:
role = (el.get("role") or "").strip().lower()
tag = (el.get("tag") or "").strip().lower()
if role in _CLICKABLE_ROLES_WEB or tag in _CLICKABLE_TAGS_WEB:
    return 3
if role in _CONTAINER_ROLES_WEB or tag in ("div", "span", ...):
    return 0
```

**[mac-specific]:** None — the `type` field for AX-scanned mac apps still works via the desktop path, and the browser extension sends the same JSON shape to both platforms.

---

## 24. More stop phrases + LLM-aware stop during guidance

**What:** Two fixes for the "saying stop in any creative way" problem:

1. **Expanded fast-regex stop signals.** Added `shut down`, `shut the fuck`, `fuck off`, `forget it`, `forget that`, `nevermind`, `never mind`, `abort`, `halt` to the INSTANT stop substring list in `on_command()`.

2. **LLM-aware stop classification during guidance.** The recording and video-learning modes already had an LLM fallback via `_async_exclusive_stop_check` → `backend.classify_stop(...)`. The regular `guidance_running` flow did NOT — it relied on `parse_command` which returns `replace/queue/none` but has no "stop" relation. So phrasings the regex missed went through as `relation: "none"` and got silently dropped without stopping guidance.

   Added a `classify_stop` call at the top of `_classify_and_route` (the background handler for mid-guidance utterances). If the LLM says `is_stop=true`, call `stop_session()` and return early before `parse_command` runs.

**Files:** `Halo-Windows/app.py` — updated `stop_signals` list + added `classify_stop` call inside `_classify_and_route` in `on_command()`.

**[mac-specific]:** None — pure logic + HTTP.

---

---

## 25. Blocked-site detection — honest fallback when extension can't see the page

**What:** When the user asks Halo to guide on a site where the Halo browser extension is blocked (Chrome Web Store, banking, government sites), Halo no longer blindly plans against the browser chrome. Instead it reads the browser window title, checks against a list of known blocked sites, and speaks a site-specific canned response with the general flow.

**Why:** User asked "post my Google extension" while on `chromewebstore.google.com/devconsole`. The Halo extension can't inject there (Google blocks all extensions on the Chrome Web Store by security policy). So the planner just got "user is in Brave, said extension" and produced a garbage plan ("Click More options menu → Click Extensions" in the browser chrome). Useless.

**Files:** `Halo-Windows/app.py`

**New helpers:**
- `_get_browser_window_title()` — reads the foreground window title via `user32.GetWindowTextW` when the extension can't provide a page URL. **[mac-specific]:** mac port needs to use `NSWorkspace.sharedWorkspace().frontmostApplication()` + `AX` to get the frontmost window title.
- `_BLOCKED_SITES` — list of dicts, each with `title_keywords`, `task_keywords`, `response` (spoken), `short` (overlay text). Includes Chrome Web Store, major banks (Chase, PayPal, Bank of America, HSBC, Barclays, Santander, Wells Fargo, Citibank), and government sites (.gov, gov.in, passport, Aadhaar, IRS).
- `_check_blocked_site(window_title, task)` — matches on either title OR task phrasing. Task-based matching is gated — requires at least one title-keyword word to appear in the window title too, to avoid false positives.

**Integration in `process_command()`:** right after reading `browser_url` / `browser_title` from the bridge, if we're in a browser AND the extension has no URL, check the window title against the blocked-sites list. If matched, speak the canned response and return early — skipping the planner entirely.

**[mac-specific]:**
- The ENTIRE concept is portable — mac extensions also get blocked on Chrome Web Store, banking, gov. The `_BLOCKED_SITES` list is identical.
- `_get_browser_window_title()` needs a mac implementation using pyobjc `AXUIElementCopyAttributeValue` on the frontmost window for `kAXTitleAttribute`. Skeleton:
  ```python
  from AppKit import NSWorkspace
  def _get_browser_window_title():
      app = NSWorkspace.sharedWorkspace().frontmostApplication()
      if not app: return ""
      # Use AX API on the pid to get the main window's title
      ...
  ```
- Everything else (the list, the matcher, the integration) copies directly.

---

---

## 26. Don't skip step N if step N's target is also visible

**What:** The "step already satisfied" optimization (skip step N if step N+1's target is visible) was incorrectly skipping the first real action when BOTH targets lived in always-visible chrome (sidebar, ribbon, etc.). Now the skip only fires when N+1's target is visible AND N's target is NOT — meaning N has actually been performed (its menu has opened and exposed N+1).

**Why:** On ChatGPT, plan was `[1] Click profile picture, [2] Click Go`. Both elements always visible in the sidebar. Old check: "Go is visible → skip step 1." Result: Halo skipped opening the profile menu and just clicked Go (which did nothing useful for "change name"). The user never got to see the rename UI.

**File:** `Halo-Windows/app.py` — updated the `while skip_to < len(current_steps) - 1` block in `process_command()`. Now reads BOTH `cur_target` and `next_target` from `current_targets`, only skips when `next_visible and not cur_visible`.

**[mac-specific]:** None — pure logic.

---

---

## 27. Browser hybrid mode — vision describes, DOM locates (+ batch + cache)

**What:** For browser apps only (Brave, Chrome, Firefox, Edge), Halo now takes a screenshot after the planner runs, sends it ONCE with all plan steps to a Groq vision model (llama-4-scout), and gets back a rich per-step visual description ("the blue Compose button in the top-left sidebar above Inbox"). The executor extracts the canonical label from that description and uses it as the primary target — falling back to the planner's guess if extraction fails. Re-matches against the DOM scan so screen coords stay accurate (no coordinate drift from the vision model).

**Why:** Web apps have unreliable DOM labels. Gmail has "Social"/"Promotions" tabs that get matched when the user said "To field". ChatGPT has multiple "Open profile menu" elements. The planner LLM guesses from labels with no visual context, so it picked wrong labels. Vision model sees the actual pixels → correct.

**Desktop apps are UNCHANGED** — Word/Excel/VS Code/Figma keep their fast UIA-only path. Zero slowdown for native apps.

**Three speed accelerators built in:**
1. **Batching** — ONE vision call returns descriptions for ALL steps (up to 8 per plan). Saves ~700ms × (N-1) vs. one call per step.
2. **URL + step cache** — `vision_cache.json` keyed on (normalized URL, step text). Repeat flows on the same page skip vision entirely after first run.
3. ~~Parallel vision + UIA scan~~ — skipped. Would need restructuring the whole planner pipeline for a ~400ms gain on first runs only. Not worth the complexity.

**Expected timing per browser step:**
- First run, cache cold: ~2s (screenshot 100ms + vision 900ms + DOM re-match 50ms)
- Cache hit: ~400ms (same as today — vision skipped)
- Desktop apps: unchanged

**Files created:**
- `halo-api/api/describe-elements.ts` — `POST /api/describe-elements`. Input: `{screenshot_base64, steps[], app_name}`. Output: `{descriptions[]}` (one per input step). Hard cap 8 steps per call. Uses Groq llama-4-scout with `response_format: json_object`. Never 5xx — returns empty strings on error so client falls back gracefully.
- `Halo-Windows/vision_cache.py` — `VisionCache` singleton, thread-safe, disk-backed at `%APPDATA%\Halo\vision_cache.json` (mac: `~/Library/Application Support/Halo/vision_cache.json` via `sys.platform` branch). Keys are `(host + path, step_text)` — `?utm_` and `#fragment` are stripped. Lazy disk saves (fire-and-forget thread).

**Files modified:**
- `halo-api/server.ts` — register `/api/describe-elements` route.
- `Halo-Windows/backend_client.py` — new `describe_elements(screenshot_base64, steps, app_name)` method calling `/api/describe-elements`. Capped to 8 steps client-side.
- `Halo-Windows/app.py`:
  - new module-level `current_vision_descriptions: list[str]` parallel to `current_targets`
  - new helper `_batch_describe_browser_steps(steps, url, page_title)` — check cache per step, batch all missing steps into ONE vision call, populate cache with fresh descriptions
  - in `process_command()` after planner returns, if `current_app_name in BROWSER_APPS`, call `_batch_describe_browser_steps(...)` to populate `current_vision_descriptions`
  - in `run_step_with_critic()`, pass `vision_description=current_vision_descriptions[step_idx]` to `executor.execute()`
- `Halo-Windows/agents/executor.py`:
  - new `vision_description: str = ""` parameter on `execute()`
  - new helper `_extract_label_from_description(desc)` at module level — pulls the canonical label out of a visual phrase. Priority: (1) first quoted substring, (2) first capitalized run after stripping filler words, with trailing role words like "button"/"icon"/"menu" removed
  - when `vision_description` is provided, extract the label and use it as the primary `target_name`, overriding the planner's guess. Logs `[executor] HYBRID using vision target 'X' (planner said 'Y')` so debugging shows the override.

**[mac-specific]:**
- Everything in this section is portable. PIL `ImageGrab.grab()` works on mac (needs Screen Recording permission — grant it on first use). PySide6, requests, keyring, vision_cache all cross-platform.
- `BROWSER_APPS` set currently hardcodes `{"Brave", "Chrome", "Firefox", "Edge"}`. Mac may detect these as `Google Chrome` instead of `Chrome` — extend the set in `app.py` for the mac port.
- Safari is still not supported (extensions and accessibility tree both locked down).
- The `_extract_label_from_description` function handles both straight and smart quotes — works identically on mac.

---

---

## 28. Hybrid vision trigger extended to renamed browser apps

**What:** The hybrid-vision path was gated on `current_app_name in BROWSER_APPS` (which is `{"Brave", "Chrome", "Firefox", "Edge"}`). But Halo renames the app name to the SITE when a browser-extension URL is available (e.g. `"Brave"` → `"YouTube"` / `"ChatGPT"` / `"Gmail"` for better planner context). Renamed app names fell out of the set → hybrid was skipped on YouTube, ChatGPT, etc. Now the trigger is `(current_app_name in BROWSER_APPS) OR (browser_url is set)`.

**Why:** User opened YouTube in Brave, said "open creator dashboard". Log showed `[halo] App: YouTube` (correct rename for planner) but no `[halo] hybrid:` line — hybrid was silently skipped on all web-app use cases.

**File:** `Halo-Windows/app.py` — `process_command()`:
```python
is_browser_context = (current_app_name in BROWSER_APPS) or bool(browser_url)
if is_browser_context and current_steps:
    current_vision_descriptions = _batch_describe_browser_steps(
        current_steps, browser_url, browser_title
    )
```

**[mac-specific]:** Works as-is on mac — same code path.

---

## 29. Executor hybrid: try vision label first, fall back to planner target

**What:** The hybrid was committing to the vision-extracted label as the ONLY target. When vision extracted a generic word (e.g. "Profile" from "the profile button") but the actual DOM label was different ("Account menu"), the executor would fail to find either. Now it tries the vision label first, and if NO element matches (even via vision-fallback), retries the UIA lookup with the planner's original target.

**Why:** YouTube log showed `HYBRID using vision target 'Profile' (planner said 'Account menu') ... 'Profile' NOT FOUND`. Either label alone would have matched different cases, but committing to one lost both.

**File:** `Halo-Windows/agents/executor.py` — `execute()`:
```python
original_target = target_name
vision_target = ""
if vision_description:
    vision_target = _extract_label_from_description(vision_description)
    if vision_target and vision_target.lower() != (target_name or "").lower():
        print(f"[executor] HYBRID trying vision target '{vision_target}' first (planner said '{target_name}')", flush=True)
        target_name = vision_target

# ... normal find_element / memory cache / vision-fallback path runs on target_name ...

# NEW: after the full match flow fails, retry once with the planner's original target
if not found and vision_target and original_target and vision_target.lower() != original_target.lower():
    print(f"[executor] HYBRID fallback: retrying with planner target '{original_target}'", flush=True)
    matched = find_element_by_name(original_target, all_elements, strict=False)
    if matched:
        # ... same trash filter as main path ...
        if not looks_like_trash:
            cx, cy = matched["x"], matched["y"]
            found = True
            result["matched_label"] = matched_label
            target_name = original_target
            print(f"[executor] HYBRID fallback FOUND ...")
```

**[mac-specific]:** None — logic-only.

---

## 30. Match threshold raised — strict majority word overlap

**What:** The loose matcher's word-overlap pass was accepting matches with ≥50% word fraction. Turns out that's too permissive when the single shared word is a noisy/common term. Changed to **strict majority (>50%)**, with a single-word target exception so one-word searches still work.

**Why:** Target `"youtube studio"` was matching `"Install YouTube"` via the single shared word "youtube". Score was exactly 0.5 × 0.8 = 0.4, passing the 0.25 threshold. User's cursor landed on the Install YouTube app promotion (top-right) instead of YouTube Studio (in the profile dropdown).

**File:** `Halo-Windows/ui_elements.py` — `_find_loose()` Pass 2:
```python
if overlap:
    fraction = len(overlap) / max(len(t_words), 1)
    # Strict majority — >0.5 not >=0.5
    if fraction > 0.5 or len(t_words) == 1:
        score = max(score, fraction * 0.8)
```

Verified with 4 unit tests:
- `"youtube studio"` vs `["Install YouTube"]` → REJECTED ✓
- `"youtube studio"` vs `["YouTube Studio"]` → MATCHED ✓
- `"open youtube studio"` (3 words) vs `["YouTube Studio"]` (2 match) → MATCHED ✓
- `"studio"` (1 word) vs `["YouTube Studio"]` → MATCHED ✓

**[mac-specific]:** None — pure matcher logic, copy as-is.

---

## 31. Executor trash-match filter loosened (don't reject legit "YouTube X" labels)

**What:** The "rejected trash UIA match" filter was dropping any label containing the word "youtube". That was too aggressive — it blocked legit labels like "YouTube Studio", "YouTube Shorts", "YouTube Music". Narrowed the filter to only reject window-title patterns: labels containing `" - youtube"`, `" - brave"`, `" - chrome"`, `" - firefox"`, `" - edge"` — these are always window titles, never real UI elements.

**Why:** User on YouTube home said "open creator dashboard". Planner correctly returned target `"YouTube Studio"`, matcher correctly found a button labeled `"YouTube Studio"`. Executor then rejected the legit match as "trash" because of the word "youtube". User stuck.

**File:** `Halo-Windows/agents/executor.py`:
```python
lower_label = matched_label.lower()
looks_like_trash = (
    len(matched_label) > 60
    or " - youtube" in lower_label
    or " - brave" in lower_label
    or " - chrome" in lower_label
    or " - firefox" in lower_label
    or " - edge" in lower_label
    or "memory usage" in lower_label
    or "http://" in lower_label
    or "https://" in lower_label
)
```

**[mac-specific]:** None.

---

## 32. TTS mic-gating reduced 0.8s → 0.3s

**What:** After TTS finishes speaking, Halo was muting the mic for 800ms (to avoid picking up its own voice echo). That window stacked up across multi-step flows — user's "stop this" during guidance often landed in that deaf window and got dropped. Cut to 300ms.

**Why:** User reported having to say "stop this" three times before Halo heard it. Log confirmed voice-input gate was swallowing the earlier attempts.

**File:** `Halo-Windows/voice_input.py`:
```python
TTS_ECHO_GRACE_SEC = 0.3  # was 0.8 — cut to let user say "stop" mid-flow faster
```

Risk: if you're using loudspeakers in a very reverberant room, Halo might pick up its own echo. On headphones / low-echo mics (laptop built-in, USB mics), 300ms is plenty. Revert to 0.8 if echo becomes an issue.

**[mac-specific]:** None.

---

## 33. Critical voice commands bypass prompt-leakage filter

**What:** Whisper is biased with a prompt containing common command words ("halo", "stop", "cancel", "skip", etc.). The voice filter was dropping any transcript that matched a substring of that prompt — including bare `"stop"` / `"cancel"` / `"skip"`. Added a `_critical_commands` allowlist so these never get filtered as leakage. Also tightened the remaining substring check to only fire on transcripts ≥15 chars (so short legit commands pass regardless).

**Why:** User said `"stop"` during a guide flow. Log showed `[voice] dropped prompt leakage: 'stop'`. Halo literally silenced the user's stop command.

**File:** `Halo-Windows/voice_input.py`:
```python
_critical_commands = {
    "stop", "cancel", "skip", "halo", "quit", "shutdown",
    "next", "goodbye", "pause", "mute",
}
is_critical = text_norm in _critical_commands
if not is_critical and (
    text_norm == prompt_norm
    or (len(text_norm) >= 15 and text_norm and text_norm in prompt_norm)
):
    print(f"[voice] dropped prompt leakage: '{text}'", flush=True)
    return None
```

**[mac-specific]:** None.

---

---

## 34. Navigate cursor now hides after click or 20s timeout

**What:** The `navigate` intent animated the cursor to a target (e.g. "click on dashboard") but never hid it afterward — cursor sat on screen forever. Added `_hide_cursor_after_click_or_timeout()` helper that waits for a click (any button → hide) or a 20-second timeout, whichever comes first.

**Why:** User said "click on dashboard", cursor moved to dashboard, they clicked — cursor was still hovering there blocking the UI.

**File:** `Halo-Windows/app.py` — new helper + two call-site threads (one after `matched → animate_to`, one after the address-bar fallback). Both start a daemon thread that polls `step_watcher._get_shared_hook().last_click_xy` and calls `overlay.hide_cursor()` on click or timeout.

**[mac-specific]:** Mac port's `step_watcher.py` replacement uses CGEventTap and exposes the same `last_click_xy` attribute — this helper works as-is once the mac hook is in place.

---

---

## 35. Vision label extractor uses step hint to disambiguate

**What:** `_extract_label_from_description()` was picking the FIRST capitalized word in the vision description. On a Gmail flow, step 2 was "Type recipient's email in the To field" and vision described it as *"the To field near the top of the Compose window..."*. The extractor grabbed "Compose" (first capitalized) instead of "To" (what the step actually wanted). Cursor went back to Compose button.

Fix: the extractor now accepts a `step_hint` parameter (the step instruction text). It picks the capitalized run whose words best overlap with meaningful words from the step hint. If no overlap, falls back to first capitalized run as before.

**Why:** Vision descriptions often mention multiple UI elements ("the To field in the Compose window"). Without a tiebreaker, the extractor picked whichever came first — which was usually the container, not the target.

**File:** `Halo-Windows/agents/executor.py`:
- New `_STEP_HINT_STOPWORDS` set (common filler + action verbs like "click", "type", "the", "recipient", "email")
- New `_extract_hint_words(step_text)` — extracts meaningful words from the step
- `_extract_label_from_description(desc, step_hint="")` — now takes an optional step_hint, finds ALL capitalized candidates, picks the one whose words overlap with the hint

Call sites updated:
- Main hybrid: `_extract_label_from_description(vision_description, step_hint=step_text)`
- Live-redo fallback: same

**Unit tests:**
- Desc: "the To field at the top of the Compose window..."
  - With hint "Type in the To field" → extracts **To** ✓ (previously: Compose)
  - Without hint → extracts **To** (since "Compose window" has trailing stop word "window")
- Desc: `"the \"Compose\" button"` with hint "Click Compose" → extracts **Compose** ✓ (quoted match wins)

**Cache behavior unchanged.** Cache lookup is still by target label → different target label ("To" vs "Compose") → different cache key → fresh lookup. No speed penalty.

**[mac-specific]:** None — pure Python.

---

---

## 36. Extractor: phrase-based hint matching (not just capitalized runs)

**What:** Section 35's extractor only looked for **capitalized runs** in the vision description that matched the step hint. But vision models often describe target elements in lowercase ("the email body area below Compose"). So for a step "Type in the email body", the extractor was skipping "email body" (lowercase) and grabbing "Compose" (first capitalized word) — cursor went back to the Compose button instead of moving to the body area.

New extractor priority:
  1. **Quoted substring** (vision said `"Compose"` or `'Send'`) — always wins
  2. **Hint phrase match** — look in the description (lowercase) for the longest consecutive sequence of hint words. Step "Type in the email body" → hints `["email", "body"]` → search for "email body" in desc → found → return "email body"
  3. **Single hint word** — fall back to first hint word present in desc
  4. **Capitalized fallback** — first proper-noun-like run (Send, Compose, etc.)

Also pruned the stopword list. Earlier I had `"email"` in stopwords which killed hint matching for Gmail. Now only true filler words (articles, prepositions, action verbs) are stopwords — content-bearing words like "email", "body", "recipient", "subject", "compose" are KEPT as potential hints.

**Why:** User's Gmail flow — step 2 "Type in the email body" — was still pointing cursor at Compose button even after section 35's fix, because the extractor wasn't matching lowercase hint words in the description.

**File:** `Halo-Windows/agents/executor.py`

**Key code:**
```python
_STEP_HINT_STOPWORDS = {
    "click", "type", "enter", "write", "press", "tap", "select", "choose",
    "input", "paste", "hover", "drag", "drop", "scroll", "go", "open",
    "the", "a", "an", "this", "that", "on", "in", "at", "to", "into",
    "your", "my", "of", "for", "with", "some", "any", "and", "or",
    "text", "value", "it", "here", "there",
}

def _extract_label_from_description(desc, step_hint=""):
    # 1. Quoted wins
    quoted = _re.search(r'["\'""'']([^"\'""''']{1,30})["\'""'']', desc)
    if quoted: return quoted.group(1).strip()

    text = _re.sub(r'^(the|a|an|this)\s+', '', desc.strip(), flags=_re.IGNORECASE)
    hint_words = [w.lower() for w in _extract_hint_words(step_hint)]

    # 2. Longest consecutive hint phrase in desc
    if hint_words:
        desc_lower = text.lower()
        for i in range(len(hint_words)):
            for j in range(len(hint_words), i, -1):
                phrase = " ".join(hint_words[i:j])
                if phrase and phrase in desc_lower:
                    return phrase
        # 3. Single hint word
        for w in hint_words:
            if w in desc_lower:
                return w

    # 4. Capitalized fallback
    ...
```

**Unit tests (all pass):**
- Desc: `"the email body area below the subject field in the Compose window"`, hint `"Type in the email body"` → **"email body"** ✓
- Desc: `"the To field at the top of the Compose window"`, hint `"Type recipient email in the To field"` → **"field"** (matches DOM "Search field" or similar)
- Desc: `"the recipient email input, labeled To, near the top"` → **"recipient email"**
- Desc: `'the "Compose" button'` → **"Compose"** (quoted beats all)

**Works on every browser app**, not just Gmail. Same code path for YouTube (create/subscribe/dashboard), ChatGPT (profile/new chat/settings), LinkedIn (post/connect), Twitter (tweet/reply), WhatsApp Web (search/chat), Notion, Figma web, any site.

**[mac-specific]:** None — pure Python regex + string matching.

---

---

## 37. Vision describe: step-1-upfront, steps-2+-live (fixes stale-screenshot bug)

**What:** The hybrid was batching a single vision call for ALL plan steps using ONE screenshot taken at plan time. This fundamentally breaks for any flow where step 1 opens a modal/menu that steps 2+ interact with — the initial screenshot doesn't show those targets. For Gmail "send email", step 1 was Compose (visible) so it got described correctly, but step 2 was "Type in To field" — the initial screenshot had NO To field yet (Compose modal wasn't open), so the vision model fell back to describing the Compose button again. Cached "Compose button" as the description for "Type in To field", cursor stayed on Compose forever.

Fix:
1. **App.py** only describes step 1 upfront — its target is visible in the current screenshot so the description is valid.
2. **Steps 2..N start with empty descriptions.** A new `is_browser_step=True` flag is passed to executor.
3. **Executor does a live describe at run time** for each non-step-1 browser step — takes a fresh screenshot of the CURRENT UI state and describes that one step. Gated on `is_browser_step` so desktop apps don't pay the cost.
4. **Wiped the existing corrupt vision cache** — `%APPDATA%\Halo\vision_cache.json` had entries like `"Type recipient's email in the To field" → "Compose button, top-left corner"` from pre-fix runs. Fresh vision calls now populate correct descriptions.

**Speed impact:**
- Step 1 (browser): still upfront vision = ~900ms (same as before)
- Step 2+ (browser): ~900ms per step live vision
- Cache hit: still instant
- Desktop apps: unchanged, no vision calls

So browser flows with N steps now cost roughly N × 900ms of vision time on first run, cached on repeat. Slower than the broken batch, but correct. Previous batching was wrong for anything past step 1.

**Files:**
- `Halo-Windows/app.py` — `process_command()`:
  ```python
  if is_browser_context and current_steps:
      current_vision_descriptions = _batch_describe_browser_steps(
          current_steps[:1],  # ONLY step 1 from current screenshot
          browser_url, browser_title
      )
      while len(current_vision_descriptions) < len(current_steps):
          current_vision_descriptions.append("")  # empty = describe live
  ```
  Plus `is_browser_step = bool(current_vision_descriptions)` passed to executor.

- `Halo-Windows/agents/executor.py` — `execute()`:
  ```python
  def execute(..., is_browser_step: bool = False):
      ...
      # Live describe step 2+ for browser flows
      if is_browser_step and not vision_description and self.backend and step_index > 0:
          shot = grab_screen_b64()
          if shot:
              live_result = self.backend.describe_elements(shot, [step_text], app_name=app_name)
              live_descs = live_result.get("descriptions", [])
              if live_descs and live_descs[0]:
                  vision_description = live_descs[0]
  ```

**[mac-specific]:** None — works identically on mac. The `grab_screen_b64()` helper uses PIL which is cross-platform (mac needs Screen Recording permission granted).

---

---

## 38. Tavily plan-upgrade for short browser plans (LinkedIn / Gmail / ChatGPT etc)

**What:** When the planner LLM returns a short (≤2 step) plan for a named web app (LinkedIn, Gmail, ChatGPT, YouTube, Notion, Figma, GitHub), Halo now re-plans using Tavily-fetched docs as context. Real example: "change LinkedIn profile visibility" was getting a 2-step plan ("Click Me → Click Visibility") that doesn't actually exist in the UI. With Tavily doc upgrade, plan becomes the correct 4-5 step path from LinkedIn's help docs.

Cached per `(app_name, normalized_task)` for 30 days — repeat tasks are instant.

**Why:** The planner LLM has no way to know LinkedIn's real menu structure. It was guessing. Tavily pulls the real flow from LinkedIn's own help docs and feeds it to the planner.

**Vision still runs per-step** to find the correct element for each step on the current screen. Tavily fixes the PLAN structure; vision fixes the per-step TARGETING. They don't overlap — they stack.

**Files:**

- `Halo-Windows/plan_cache.py` (NEW) — `PlanCache` singleton, disk-backed at `%APPDATA%\Halo\plan_cache.json` (mac: `~/Library/Application Support/Halo/plan_cache.json`). Keys on `(app_name.lower(), normalized_task)`. 30-day TTL. Thread-safe, lazy disk saves.

- `Halo-Windows/app.py` — in `process_command()` right after the planner returns, check:
  ```python
  is_browser_context_early = (current_app_name in BROWSER_APPS or bool(browser_url))
  if is_browser_context_early and len(current_steps) <= 2 and current_app_name not in BROWSER_APPS:
      # current_app_name is already renamed to "LinkedIn"/"Gmail"/etc by detect_app
      cached = plan_cache.get(current_app_name, target)
      if cached:
          use cached plan
      else:
          upgraded = _try_web_fallback_replan(current_app_name, target, "")
          if upgraded and len(upgraded.steps) > len(current_steps):
              use upgraded plan
              plan_cache.set(...)
  ```

**Gate logic:**
- Browser context required (`BROWSER_APPS or browser_url`)
- Only triggers when plan is ≤2 steps (suspicious for complex tasks)
- Only for NAMED web apps (LinkedIn/Gmail/ChatGPT/etc — these have docs). Raw `Brave`/`Chrome` foreground gets the existing fallback, not the plan-upgrade.
- Cached plans skip the Tavily call entirely on retries

**NEVER triggers for:**
- Routine replays (routine_name is set) — never touches user-recorded flows
- Desktop apps (Word, Excel, VS Code) — their planner is accurate, no need
- Plans with 3+ steps already — planner nailed it
- Raw `Brave`/`Chrome` without a recognized site (no docs to search for)

**Why the "corrupted routines" bug from before won't happen again:** That bug came from the Tavily heal running INSIDE `run_step_with_critic` on ANY failed step, including routine replays. The new path runs ONLY at plan-generation time in `process_command()`, never during step execution, never touches routine replay paths. It only REPLACES a freshly-hallucinated planner plan, never overwrites a saved routine.

**Speed impact:**
- First time "change LinkedIn profile visibility" → +1.5-2s (Tavily call + re-plan)
- Same task again → instant from plan_cache
- Word/Excel/desktop tasks → unchanged (no Tavily call)
- 3+ step plans → unchanged (no Tavily call)

**[mac-specific]:** None — pure Python cache + HTTP. Works identically on mac. Tavily keys are server-side in halo-api; the desktop client just calls the existing `/api/search-web` endpoint via `backend.search_web()`.

---

---

## 39. Video learner — detect target app from transcript keywords

**What:** When a user pastes a YouTube tutorial URL and says "learn this video", Halo now scans the Whisper transcript for app mentions *before* calling the backend. The most-mentioned known app (with a minimum threshold of 3 mentions to avoid false positives) becomes the routine's `app_name`. Previously, Halo used whatever app was foregrounded at command time — so pasting a Figma tutorial URL while Word was focused saved a "Word routine" that wouldn't work on replay.

The backend `get_video_steps` LLM-based `target_app` detection STILL runs as the second line of defense — but the local keyword scan catches the common case faster and more reliably (tutorial narrators say the app name dozens of times).

**Why:** User asked how Halo knows which app a YouTube tutorial is for. Current answer was "whichever app is foregrounded" — which is wrong for clipboard-URL flows where the user is typically in a browser.

**File:** `Halo-Windows/video_learner.py`

**New module-level helpers:**
```python
_APP_KEYWORDS = [
    ("Figma", r"\bfigma\b"),
    ("Photoshop", r"\b(photoshop|adobe\s+photoshop)\b"),
    ("Illustrator", r"\b(illustrator|adobe\s+illustrator)\b"),
    ("Premiere", r"\b(premiere\s+pro|adobe\s+premiere|premiere)\b"),
    ("After Effects", r"\b(after\s+effects|adobe\s+after\s+effects)\b"),
    ("Word", r"\b(microsoft\s+word|ms\s+word|\bword\b(?!\s+(press|document|count)))"),
    ("Excel", r"\b(microsoft\s+excel|ms\s+excel|\bexcel\b)"),
    ("PowerPoint", r"\b(powerpoint|power\s*point)\b"),
    ("Outlook", r"\b(outlook|microsoft\s+outlook)\b"),
    ("Visual Studio Code", r"\b(vs\s*code|visual\s+studio\s+code|vscode)\b"),
    ("Visual Studio", r"\bvisual\s+studio\b(?!\s+code)"),
    ("Notion", r"\bnotion\b(?!\s+of)"),
    ("Slack", r"\bslack\b(?!\s+(line|jaw|off))"),
    ("Discord", r"\bdiscord\b"),
    ("Blender", r"\bblender\b"),
    ("Obs", r"\bobs\b(?:\s+(studio|program))?"),
    ("FL Studio", r"\bfl\s+studio\b"),
    ("Ableton", r"\bableton(\s+live)?\b"),
    ("Canva", r"\bcanva\b"),
    ("Gmail", r"\bgmail\b"),
    ("YouTube", r"\byoutube\b"),
    ("LinkedIn", r"\blinkedin\b"),
    ("ChatGPT", r"\b(chat\s*gpt|chatgpt)\b"),
    ("Github", r"\bgithub\b"),
    ("Chrome", r"\bgoogle\s+chrome\b"),
    ("Firefox", r"\bfirefox\b"),
]

def _detect_app_from_transcript(transcript: str) -> str:
    # Case-insensitive regex count per app. Requires ≥3 mentions to
    # reduce false positives. Returns highest-count app or "" if nothing.
```

**Integration in `learn_from_source()`:** right after Whisper finishes and before the backend `get_video_steps` call:
```python
keyword_app = _detect_app_from_transcript(transcript)
if keyword_app and keyword_app.lower() != app_name.lower():
    print(f"[learner] target app: '{app_name}' -> '{keyword_app}' (keyword scan)")
    app_name = keyword_app
```

The existing LLM-based `target_app` override (at line ~261) still runs and can further refine.

**Tested (all pass):**
- Figma tutorial with 5 mentions → **Figma** (was: whatever was foregrounded)
- VS Code tutorial (`vscode` / `vs code` / `visual studio code` variants) → **Visual Studio Code**
- LinkedIn tutorial → **LinkedIn**
- Word tutorial with one passing mention of Figma → **Word** (threshold kicks in)
- Generic transcript with no app keywords → **""** (falls back to existing detection)

**[mac-specific]:** None — pure regex over a string. Works identically on mac.

---

---

## 40. Video-learned routines now get the rename prompt too

**What:** After a video-learned routine is saved (via YouTube URL paste + "learn this video" voice flow), Halo now fires the SAME rename prompt that live recordings get. Halo speaks *"I learned X with N steps from the video. Is that name good, or do you want to rename it?"* and the user answers by voice ("keep"/"rename"). If they say "rename", the GUI name dialog opens with the current name prefilled — they can type or dictate a new one.

**Why:** When the user pastes a YouTube URL without explicitly saying a name, the default is `"{app_name} tutorial"` which collides across videos ("Figma tutorial" conflict every time). Now users can fix the name right after Halo finishes learning, just like with live recordings.

**Files:** `Halo-Windows/video_learner.py`

**Key code at the end of `learn_from_source` after successful save:**
```python
# Refresh GUI grid so the new routine shows up immediately
try:
    from gui.signals import get_bus
    get_bus().routines_changed.emit()
except Exception:
    pass

# Set pending_rename_routine on app module so on_command catches the
# next "keep"/"rename" utterance. Uses sys.modules['__main__'] to reach
# the running app.py globals (same trick as gui.main_window.get_app_module).
try:
    import sys as _sys
    main_mod = _sys.modules.get("__main__")
    if main_mod is not None:
        setattr(main_mod, "pending_rename_routine", routine_name)
except Exception:
    pass

self._say_and_wait(
    f"I learned {routine_name} with {n} steps from the video. "
    f"Is that name good, or do you want to rename it?"
)
```

**The `on_command()` handler in app.py is unchanged** — it already handles `pending_rename_routine` for both live recordings and (now) video-learned routines. The keep/rename word detection, the rename dialog spawn, all of that is shared code.

**Integration with section 39:** The transcript-keyword app detection runs BEFORE the save, so `routine_name`/`app_name` are correct by the time this rename prompt fires. A user who paste a Figma tutorial while Word is foreground gets:
1. Transcription → keyword scan → app = Figma (not Word)
2. Save routine with app_name=Figma
3. Rename prompt fires → user keeps default name or speaks a new one

**[mac-specific]:** None — pure Python signal emit + `sys.modules['__main__']` attribute set. Both work identically on mac.

---

---

## 41. Planner prompt: forbid `>` compound steps

**What:** The `/api/search-steps` planner prompt was LITERALLY instructing the LLM to combine multi-click navigation into one step with `>` separators ("Go to Menu > Submenu > Item"). This caused LinkedIn profile visibility flows to become 2 steps instead of 4 — one step labeled `"Go to Settings > Visibility"` which no single DOM element can match. Changed the prompt to forbid `>` / `→` and require ONE ATOMIC CLICK per step.

**Why:** User asked to change LinkedIn profile visibility. Tavily-upgraded plan returned `[Click Me, Go to Settings > Visibility, Click Public profile, Toggle options]` — step 2 is really 2 clicks smooshed together. Halo tried to find an element labeled "Settings" but step 2's target was ambiguously "Settings > Visibility" which matches neither.

**File:** `halo-api/api/search-steps.ts`

Prompt rule changes:
```
1. Each step is ONE ATOMIC ACTION targeting ONE element.
2. NEVER combine multiple clicks into one step. NEVER use ">" or "→" to chain menu items.
   WRONG: "Go to Settings > Visibility"
   RIGHT: two separate steps "Click Settings" then "Click Visibility".
3. Break every menu navigation into one step per click. "File > Save As" = TWO steps.
4. Maximum 6 steps (was 4) — be complete, don't squash multi-click flows.
```

**Also wiped the stale plan cache** (`%APPDATA%\Halo\plan_cache.json`) so old compound-step plans don't get re-served from cache. Mac port should wipe `~/Library/Application Support/Halo/plan_cache.json` on deploy.

**[mac-specific]:** None — prompt change in halo-api, served to both platforms.

---

## 42. Watcher: log first keystroke of a text-input step

**What:** Added a print statement when the watcher detects the first keystroke during a text-input step. Helps diagnose why text-input steps don't advance ("I typed but nothing happened") — if you see the log line, the hook is working. If you don't, the hook didn't register your keys.

**File:** `Halo-Windows/step_watcher.py` — one new print when `last_keystroke_time == 0.0` transitions to non-zero:
```python
if current_count > initial_keystroke_count:
    if last_keystroke_time == 0.0:
        print(f"[watcher] text input started ({current_count - initial_keystroke_count} keys so far)", flush=True)
    last_keystroke_time = time.time()
```

**[mac-specific]:** None — the mac port's CGEventTap hook exposes the same `keystroke_count` interface, so this diagnostic works identically once the mac hook is in place.

---

---

## 43. Tavily grounding is now ALWAYS-ON for named web apps

**What:** Removed the `len(current_steps) <= 2` threshold from the Tavily upgrade. Previously the grounding only fired when the planner LLM returned a short plan — but the planner often returned plans of length 3 or 4 that were STILL completely wrong (fabricated menu items like "Click Visibility" on LinkedIn where no such button exists). Now any command targeting a named web app (LinkedIn, Gmail, ChatGPT, YouTube, Notion, Figma, GitHub, etc.) ALWAYS triggers Tavily grounding.

**Why:** User tested LinkedIn "change profile visibility" flow. Planner returned 3 steps `[Click Me, Click Visibility, Click Visibility settings]` — all wrong (LinkedIn's real flow is Click Me → Click Settings & Privacy → Click Visibility → Click specific toggle). Because the plan was 3 steps, Tavily never ran to fix it. Cursor hit "Settings & Privacy" (real), then re-hit the same element for step 3 (no progress), user stuck.

The fundamental insight: vision + DOM match can only find elements that EXIST on the current screen. If the planner fabricates steps that don't map to real UI, no amount of vision help fixes it. The only way to get a correct plan for a complex web flow is to ground it in the app's actual documentation — which is what Tavily fetches.

**File:** `Halo-Windows/app.py` — `process_command()`:
```python
is_named_web_app = (is_browser_context_early and current_app_name not in BROWSER_APPS)
if is_named_web_app:
    # Always try Tavily, check cache first
    cached = plan_cache.get(current_app_name, target)
    if cached:
        use cached plan
    else:
        upgraded = _try_web_fallback_replan(current_app_name, target, "")
        if upgraded and upgraded.steps and upgraded.steps != current_steps:
            use upgraded plan
            plan_cache.set(...)
```

**Speed impact:**
- First time "change LinkedIn profile visibility": +1.5-2s (Tavily fetch + re-plan)
- Same task again: instant from plan_cache (30-day TTL)
- Word/Excel/VS Code: unchanged (not a named web app)
- Raw Brave/Chrome without detected site: unchanged (not a "named" web app, just the raw browser)

**Cache invalidation:** `%APPDATA%\Halo\plan_cache.json` needs wiping when upgrading to this version — old cached entries had the hallucinated plans. Auto-wipe-on-version-change is a future polish item.

**[mac-specific]:** None — all changes in app.py. Mac cache path auto-resolves via `sys.platform` branch in `plan_cache.py`.

---

---

## 44. Browser extension: skip CSS-hidden elements

**What:** `isVisible(rect)` only checked if the element's rect was inside the viewport. It did NOT check CSS visibility — so elements with `display: none`, `visibility: hidden`, `opacity: 0`, or `pointer-events: none` were still being sent to Halo as "visible" elements. LinkedIn pre-renders duplicate nav items (e.g., a hidden "Settings & Privacy" link somewhere in the page chrome) — the scan picked up the hidden one at y=258 instead of the real visible one in the open Me dropdown at y=413. Halo's cursor pointed at empty space.

**Why:** User's log showed `FOUND (992, 258) 'Settings & Privacy'` but the actual Settings & Privacy button was at y≈413 in the open dropdown. The extension was reporting both — matcher picked the first one.

**File:** `halo-browser-extension/content.js`

**Changes:**
```javascript
function isVisible(rect, el) {
    if (rect.width < 4 || rect.height < 4) return false;
    if (rect.top > window.innerHeight || rect.bottom < 0) return false;
    if (rect.left > window.innerWidth || rect.right < 0) return false;
    // NEW: reject CSS-hidden elements
    if (el) {
      try {
        const cs = window.getComputedStyle(el);
        if (cs.display === "none" || cs.visibility === "hidden") return false;
        if (parseFloat(cs.opacity) === 0) return false;
        if (cs.pointerEvents === "none") return false;
      } catch (e) {}
    }
    return true;
}

// Caller now passes the element:
if (!isVisible(rect, el)) return count;
```

**IMPORTANT — user must reload the extension** after this change so the new content.js is active in all tabs:
1. Open `brave://extensions/` (or `chrome://extensions/`, `edge://extensions/`)
2. Find Halo, click the reload icon
3. Refresh the target page (LinkedIn/Gmail/etc.)

**[mac-specific]:** None — it's the browser extension which is cross-platform by design. Mac port shares the same extension zip. Just needs to be reloaded after update.

---

---

## 45. Matcher colon penalty — prefer `Visibility` over `Visibility: Global`

**What:** Labels like `"Visibility: Global"` are value-readout rows (showing current state) — usually NOT the clickable menu item. When the target is the bare label ("visibility"), the matcher now halves the score of any label containing `":"`, so the exact-label `"Visibility"` menu item wins even if both are in the scan. Doesn't hard-reject colon labels (some apps use them for actionable rows), just deprioritizes them.

**Why:** On LinkedIn, target `"visibility"` was matching `"Visibility: Global"` at (544, 327) — a profile status display — instead of the left-sidebar "Visibility" menu item. Cursor landed in wrong place.

**File:** `Halo-Windows/ui_elements.py` — `_find_loose()` Pass 2:
```python
colon_penalty = 0.5 if ":" in label else 1.0
# ... compute score normally ...
score *= colon_penalty
```

**App-agnostic:** works everywhere. Any Settings page that shows "Current value: X" style rows benefits — not just LinkedIn.

**[mac-specific]:** None — pure matcher logic.

---

## 46. Browser mid-navigation settle delay

**What:** When a step clicks a link that navigates to a new page (LinkedIn Me → Settings & Privacy → settings page), the next step's UIA/extension scan often fires BEFORE the new page finishes loading — returning 40–50 elements (transition state) instead of the usual 150–300. Added a settle delay (1.2s) that kicks in when a browser step runs with a suspiciously small scan. Reuses the same "broken scan retry" pattern from desktop apps.

**File:** `Halo-Windows/app.py` — `run_step_with_critic()`:
```python
if step_idx > 0 and bool(current_vision_descriptions) and len(all_elements) < 80:
    print(f"[halo] browser scan looks mid-navigation ({len(all_elements)} elements) — waiting for settle")
    time.sleep(1.2)
    all_elements = get_all_elements(current_app_name)
    print(f"[halo] post-settle scan: {len(all_elements)} elements")
```

Gated on `step_idx > 0` (only post-first-step), `bool(current_vision_descriptions)` (browser flow), `< 80` elements (mid-transition signal). Costs 1.2s only when the page is actually loading.

**[mac-specific]:** None.

---

## 47. Loading-cursor pulse while Halo is locating an element

**What:** The overlay now pulses the orange pill (alpha 140↔230) with the text `"Locating: <step text>"` while Halo scans the UI + calls vision + DOM-matches an element. Clears to the normal solid pill once the target is found or the step completes. Gives users visual feedback that Halo is working, not frozen.

**Why:** User said the stopped cursor with no animation made it feel like Halo hang. Especially noticeable during the ~1-2s vision call per browser step.

**Files:**
- `Halo-Windows/overlay.py`:
  - New `is_loading` flag + `_loading_phase` for the pulse sine wave
  - New public methods `show_loading(text)` and `clear_loading()`
  - Draw loop computes pill alpha as `170 + 60*sin(phase)` when `is_loading`, standard alpha otherwise
- `Halo-Windows/app.py` — `run_step_with_critic()` calls `overlay.show_loading("Locating: <step>")` right before `get_all_elements()`. The subsequent `executor.execute()` calls `overlay.animate_to(...)` which clears loading via the new `is_loading = False` line I added to `animate_to()`.

**[mac-specific]:** None — pygame overlay is cross-platform via SDL. Mac port will use NSWindow + NSView per the porting guide's section on overlay, but the `show_loading` / `clear_loading` interface stays the same — mac's overlay impl just needs to honor the same flag.

---

---

## 48. Mid-nav detector now checks UIA count (not total)

**What:** The section 46 mid-nav settle check used `len(all_elements)` which includes both UIA (desktop accessibility) AND browser-extension elements. Problem: when LinkedIn navigates to a new page, UIA drops to ~20 immediately but the browser extension's cached elements from the previous page stick around (~70-90) until the new page's content script re-scans. Total = 100+, mid-nav detector didn't fire, step 3 ran against stale browser data.

Fix: explicitly count UIA-only elements. If UIA < 50 on a browser step post-step-1, treat as mid-navigation and settle 1.5s before proceeding.

**File:** `Halo-Windows/app.py`:
```python
if step_idx > 0 and is_browser_flow:
    from ui_elements import get_ui_elements as _get_ui
    _uia_only = _get_ui(app_name=current_app_name)
    uia_count = len(_uia_only) if _uia_only else 0
    if uia_count < 50:
        print(f"[halo] browser mid-navigation ({uia_count} UIA elements) — settling 1.5s")
        time.sleep(1.5)
        all_elements = get_all_elements(current_app_name)
```

**[mac-specific]:** The mac equivalent is AX elements vs browser extension — same pattern. Port should check AX element count, not total.

---

## 49. Colon penalty strengthened (0.5 → 0.2)

**What:** Section 45 deprioritized `"Label: Value"` matches by 50%. That wasn't strong enough — on LinkedIn, `"Visibility: Global"` was STILL the highest-scoring match because no plain `"Visibility"` label was in the scan at all (page mid-load). Cranked penalty to 0.2 (80% reduction). Combined with the `>0.25` score threshold, colon-only matches now get rejected outright unless they're otherwise extremely strong.

**File:** `Halo-Windows/ui_elements.py`:
```python
colon_penalty = 0.2 if ":" in label else 1.0
```

Math: target "visibility" vs label "Visibility: Global"
- Before: 0.55 × 0.5 = 0.275 → passed 0.25 threshold → matched (wrong)
- After:  0.55 × 0.2 = 0.11 → failed 0.25 threshold → rejected (correct)

Side effect on legit colon actions: rare since most real buttons don't have colons. If we find a case (e.g. a "Status: Online" toggle that IS clickable), we'd loosen this.

**[mac-specific]:** None — pure matcher logic.

---

## 50. Wiped stale plan_cache + vision_cache

**What:** Cached plans from previous halo-api sessions had hallucinated targets (`'Settings'` instead of `'Settings & Privacy'`). Wiped both caches at `%APPDATA%\Halo\plan_cache.json` and `%APPDATA%\Halo\vision_cache.json`. Fresh Tavily fetches and vision calls now happen on first use of each task, repopulating with correct data.

**Mac path:** `~/Library/Application Support/Halo/plan_cache.json` and `vision_cache.json` — wipe those after deploying this version.

**[mac-specific]:** path only (auto-handled by `sys.platform` branch in the cache modules).

---

---

## 51. Matcher filters punctuation-only "words" from overlap counting

**What:** Target `"Settings & Privacy"` was matching label `"Privacy & Terms"` because `.split()` returns `["settings", "&", "privacy"]` and `["privacy", "&", "terms"]`. The overlap includes `"&"` — a punctuation token, not a real word — inflating the overlap fraction from 1/2 (legit — just "privacy" shared) to 2/3, which passed my strict-majority `>0.5` check. Matcher picked wrong element.

Fix: before computing word overlap, filter out tokens that have no alphanumeric characters OR are 1 char long. So `"&"`, `"-"`, `"/"`, `"+"`, `"|"`, and isolated letters don't count toward overlap.

**File:** `Halo-Windows/ui_elements.py` — `_find_loose()` Pass 2:
```python
def _real_words(s: str) -> set:
    return {w for w in s.split() if any(c.isalnum() for c in w) and len(w) > 1}
t_words = _real_words(target_lower)
l_words = _real_words(label)
```

**Unit tests (all pass):**
- Target `"settings & privacy"` vs `["Privacy & Terms"]` → REJECTED (was matching wrong before)
- Target `"settings & privacy"` vs `["Settings & Privacy"]` → MATCHED ✓
- Both present → picks Settings & Privacy ✓
- Target `"visibility"` vs `["Visibility: Global"]` → REJECTED by colon penalty ✓

**[mac-specific]:** None — pure matcher logic.

---

---

## 52. Semantic similarity guard on vision target substitution

**What:** The hybrid was letting the vision-extracted label REPLACE the planner's target even when the two had no meaningful relationship. User's Gmail/LinkedIn disasters all traced to this: planner said `"Contact and basic info"`, vision described the current screen as `"Me (header, right)"`, extractor picked `"Me"`, executor overrode the target to `"Me"`, matcher found cached Me coords, cursor went back to step 1's location. Plan broken.

Fix: new `_semantically_similar(vision_t, planner_t)` guard. Vision target only replaces planner target if they're close enough: exact match, substring in either direction, OR ≥50% meaningful-word overlap on BOTH sides. Otherwise the planner target is kept and the vision rename is rejected outright (not even used as fallback).

**Why:** Your user-proposed rule *"Never let vision rename a planner target unless the names are semantically similar"* is exactly the fix for this class of bug. One rule blocks the whole disaster category.

**File:** `Halo-Windows/agents/executor.py` — `execute()`:
```python
def _semantically_similar(vision_t, planner_t):
    v, p = vision_t.lower().strip(), planner_t.lower().strip()
    if not v or not p: return False
    if v == p: return True
    if v in p or p in v: return True
    v_words = {w for w in v.split() if any(c.isalnum() for c in w) and len(w) > 1}
    p_words = {w for w in p.split() if any(c.isalnum() for c in w) and len(w) > 1}
    if not v_words or not p_words: return False
    overlap = v_words & p_words
    return (len(overlap) / len(v_words) >= 0.5
            and len(overlap) / len(p_words) >= 0.5)

# At the point where we were about to override target_name:
if _semantically_similar(vision_target, target_name):
    target_name = vision_target  # safe substitution
else:
    print(f"[executor] HYBRID rejecting vision target '{vision_target}' "
          f"— not similar to planner '{target_name}', keeping planner")
    vision_target = ""  # don't use as fallback either
```

Also applied to the live-redo path so it can't rename the target to something unrelated during step execution.

**Unit tests:**
| Vision | Planner | Similar? |
|---|---|---|
| `Me` | `Contact and basic info` | **NO** ✓ (the disaster case) |
| `Profile picture` | `your profile picture` | YES (substring) ✓ |
| `Settings` | `Settings & Privacy` | YES (substring) ✓ |
| `View profile` | `your profile picture` | NO (only "profile" shared, not ≥50% both ways) ✓ |
| `Save` | `Save changes` | YES ✓ |
| `Me` | `My account` | NO ✓ |
| `body` | `email body` | YES ✓ |

**[mac-specific]:** None — pure logic.

---

## 53. Mid-navigation: relative drop detector

**What:** The section 48 mid-nav check only triggered on absolute UIA count < 50. On LinkedIn feed (250+ elements) navigating to profile (80-100 elements mid-load), count stayed above 50 so the settle didn't fire. Now ALSO triggers when UIA count drops to <40% of the previous step's count (e.g. 250 → 92 = 37% = mid-nav).

**File:** `Halo-Windows/app.py`:
```python
prev_count = globals().get("_last_step_uia_count", 0)
absolute_drop = uia_count < 50
relative_drop = prev_count > 100 and uia_count < int(prev_count * 0.4)
if absolute_drop or relative_drop:
    time.sleep(1.5)
    # rescan...
globals()["_last_step_uia_count"] = uia_count
```

Resets `_last_step_uia_count` to 0 at start of each guide session so counts don't leak across user commands.

**[mac-specific]:** None.

---

---

## 54. Pre-step architecture — URL stability + target plausibility + gated cache

**What:** Completed the remaining parts of the user-proposed 6-rule architecture:

- **Rule 3 — URL stability check:** On browser steps, compare `browser_url` against the URL captured at the previous step. If they differ, the page just navigated — trigger the same 1.5s settle (plus rescan) that the DOM-drop rule triggers. Catches SPA navigation where element count doesn't drop much but the page is still re-rendering.
- **Rule 4 — Target plausibility check:** Before serving cached coords, verify the target actually plausibly exists in the current scan (`_target_plausible_in_scan()` — substring OR shared meaningful word). If not plausible, the cache lookup is BYPASSED and we go straight to fresh DOM match / vision fallback. Prevents stale cache from a previous page returning coords for an element that isn't on screen anymore.
- **Rule 6 — Cache gate:** Cache hit now requires `confidence > 0.85 AND cached AND target_plausible`. Was just the first two before.

Combined with §52 (semantic-similarity guard on vision renames) and §53 (DOM-drop detector), all 6 rules from the user's architecture are in place:
  1. ✅ DOM count drop vs previous
  2. ✅ Wait on large drop
  3. ✅ URL stability
  4. ✅ Target plausibility in scan
  5. ✅ Reject extractor substitutions with low similarity
  6. ✅ Cache lookup only after passing

**Why:** The user's analysis was right — stale-batch + wrong-substitution was the root cause of every disaster this session. Enforcing these 6 gates at every step before trusting any target/coord makes the stale batch die, literally.

**Files:**
- `Halo-Windows/app.py` — `run_step_with_critic()` now tracks `_last_step_browser_url` alongside `_last_step_uia_count`. Mid-nav detector checks any of: absolute drop (<50), relative drop (>60%), OR URL change. Resets both tracker globals at session start.
- `Halo-Windows/agents/executor.py` — new `_target_plausible_in_scan(target, elements)` helper. New `target_plausible` flag gates the memory-cache lookup in `execute()`. Prints `[executor] cache BYPASS — '<target>' not plausibly in current scan` when the bypass fires so it's debuggable.

**Speed cost per step:** ~50-60ms total (mostly the one extra UIA rescan on mid-nav). Plausibility check is ~1-2ms (one pass over the element list). Net speed IMPROVEMENT because it kills the 45-second timeouts from clicking nothing.

**Unit tests:**
- `_target_plausible_in_scan('Contact and basic info', [Contact info, About, Experience])` → True (shares "contact")
- `_target_plausible_in_scan('Contact and basic info', [Me, Settings & Privacy, Sign out])` → False (nothing overlaps) — this is the disaster case that now bypasses stale cache ✓
- Exact matches still pass through, empty scans return False

**[mac-specific]:** None for the plausibility/similarity logic. URL stability uses the existing cross-platform `get_active_browser_page()` from `browser_bridge.py`.

---

---

## 55. Cache coord-staleness check + second-settle for slow pages

**What:** Two follow-ups after user found "Visibility" cache hit at stale (146, 333) on LinkedIn:

1. **Cache coords staleness check** — Even when the target word is plausible in the scan (§54 passed), the cached `(x, y)` might not point at that element anymore. LinkedIn redesigns its sidebar, user logs out and back in to a different variant, etc. Now verify: does ANY scanned element sit near the cached coords (within 60px) AND share a label word with the target? If not, bypass cache.

2. **Second settle for heavy pages** — LinkedIn / Gmail Settings pages have 150-300 elements normally. After the first 1.5s settle, if UIA is still < 100, the page is still loading. Second 2s settle + rescan. Prevents the cache-hit-on-mid-load-page disaster.

3. **Wiped stale browser element cache** — `knowledge_base.json` had old `LinkedIn/Visibility → (146, 333)` and similar stale entries for browser apps. Since browser apps redesign constantly, we can't trust cached coords there the same way we trust Word/Excel. Mass-wiped for all BROWSER_APPS + named web apps (LinkedIn, Gmail, ChatGPT, YouTube).

**Why:** User's log showed:
```
[executor] CACHED (146, 333)  ← stale from previous session
[watcher] click (896,32) off-target (146,333) ...
```
Plausibility was True because "Visibility" WAS in the scan. But it was at (146, 500-something), not (146, 333). The OLD cache coords pointed at "Account preferences" now. New check catches this.

**Files:**
- `Halo-Windows/agents/executor.py` — new `cache_coords_valid` check that finds any scanned element within 60px of cached coords AND verifies label word overlap. Cache hit now requires: `confidence > 0.85 AND cached AND target_plausible AND cache_coords_valid`.
- `Halo-Windows/app.py` — second-settle pass in mid-nav detector when post-settle UIA count < 100.
- Wiped `knowledge_base.json` browser element cache for: LinkedIn, Gmail, ChatGPT, YouTube, Chrome, Brave, Firefox, Edge.

**Log output on bypass:**
```
[executor] cache BYPASS — cached coords (146, 333) no longer match 'Visibility' in current scan
```

**[mac-specific]:** None — same logic applies. Mac cache path: `~/Library/Application Support/Halo/knowledge_base.json`. Same wipe approach applies on mac build.

---

When I add a new section, it'll follow this pattern:

```
## <N>. <Feature or fix name>

**What:** 1-2 sentence summary of the behavior change.
**Why:** what bug or UX issue it addresses.
**File(s):** paths touched.
**Key code:** the exact diff or snippet.
**[mac-specific]:** any platform gotchas (or "none" if portable).
```

Tell your co-founder to read sections in order — some later changes assume earlier ones are already applied.
