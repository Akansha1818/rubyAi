# Ruby

A voice-driven desktop assistant. You talk to it, it points an orange cursor at the right thing on screen and waits for you to click. It can also record what you do once and replay it later, or watch a YouTube tutorial and turn it into a routine you can run hands-free.

The whole thing started as a side project to stop Googling "how do I do X in Word" five times a day.

## What it does

- **Guide me** — *"Ruby, insert a table in Word"* → it scans the live UI, plans the steps, and walks you through them one click at a time.
- **Record** — *"Ruby, record my figma export routine"* → click around → *"stop recording"* → saved.
- **Replay** — *"Ruby, do my figma export routine"* → cursor points at each step, waits for your click, advances.
- **Learn from videos** — *"Ruby, watch this tutorial and save it as my report routine"* → downloads the audio, transcribes it, extracts the UI steps, saves them.
- **Selection** — highlight text or an image anywhere → *"Ruby, summarise this"* / *"translate this to Hindi"* / *"explain this"*.
- **Translate phrases** — *"Ruby, translate good morning to Japanese"* → speaks it back in a native voice for that language.

It runs alongside whatever you're doing. Speak naturally, no need to say "Ruby" before every follow-up.

## Tech stack

**Desktop client** (`Ruby-Windows/`)
- Python 3.11
- PySide6 — main GUI (sidebar + card grid + auth + settings)
- sounddevice + webrtcvad — mic capture with VAD
- edge-tts — TTS, with per-language native voice selection for translations
- pywinauto / comtypes — UI Automation tree scan for native Windows apps
- Win32 hooks via ctypes — low-level mouse hook for click detection (`SetWindowsHookExW`), foreground-window detection, clipboard
- Pillow + mss — screen capture for the vision fallback path
- yt-dlp + imageio-ffmpeg — pull audio from tutorial URLs
- keyring — auth tokens in Windows Credential Manager
- platformdirs — cross-platform config paths

**Backend** (`ruby-api/`)
- TypeScript + Express
- Groq SDK
  - `whisper-large-v3` for transcription
  - `llama-3.1-8b-instant` for fast classifiers (intent parsing, stop detection, rename response, tutorial-content gate)
  - `llama-3.3-70b-versatile` for step generation
  - `meta-llama/llama-4-scout-17b-16e-instruct` for vision (screenshot → element list)
- Supabase — auth (email/OTP + Google OAuth), routine sync, row-level security
- Tavily — web search fallback when the planner can't find docs
- Upstash Redis — auth rate limiting

**Browser extension** (`ruby-browser-extension/`)
- Vanilla JS, MV3
- Posts the active tab's URL, title, and a flat DOM scan to `localhost:5050` so the desktop client can see what's on the page

**Landing** (`ruby-landing/`)
- Static HTML, no framework

## Pipeline

Voice in → action out:

```
mic → VAD pre-roll buffer → Groq Whisper → transcript
                                              │
                                              ▼
                                    /api/parse-command
                                  (llama-3.1-8b-instant)
                                              │
                            ┌─────────────────┼─────────────────┐
                            ▼                 ▼                 ▼
                          guide            record            replay
                            │                 │                 │
                            ▼                 ▼                 ▼
                    UIA scan + browser   mouse hook        load routine
                    extension DOM merge  + element snap    re-resolve labels
                            │                 │            against live UI
                            ▼                 ▼                 │
                    /api/steps         memory.save_routine      ▼
                    (llama-3.3-70b)         (jsonl)         executor
                            │                                   │
                            ▼                                   ▼
                       executor ────────────────────► overlay (orange cursor)
                            │                                   │
                            ▼                                   ▼
                       step_watcher waits for click within radius
                            │
                            ▼
                       advance to next step
```

Other paths:

- **watch_video** → yt-dlp downloads audio → Whisper transcribes → `/api/classify-tutorial-content` rejects music/vlogs/etc. → `/api/video-steps` extracts ordered UI steps → save as routine.
- **selection** → Win32 SendInput Ctrl+C → read clipboard (CF_UNICODETEXT / CF_HDROP / CF_DIB) → restore previous clipboard → text goes to `/api/clipboard-action`, image goes to `/api/describe-image` → spoken result.
- **translate_phrase** → `/api/clipboard-action` with action=translate → reply spoken in the target language's native edge-tts voice (37 languages mapped).

The overlay is a transparent always-on-top window animating an orange cursor. Step advancement is action-gated — Ruby waits until the low-level mouse hook actually sees a click within ~80px of the target. No time-based auto-advance.

Routines are stored as **labels, not coordinates**, so they survive resolution changes, window moves, and most layout changes. Each replay re-resolves the label against the live UI tree via fuzzy matching (with a strict-mode fallback that refuses to click semantically-adjacent elements).

## Setup

### Backend

```bash
cd ruby-api
cp .env.example .env
# fill in GROQ_API_KEY, SUPABASE_URL, SUPABASE_SERVICE_ROLE_KEY, TAVILY_API_KEY,
# UPSTASH_REDIS_REST_URL, UPSTASH_REDIS_REST_TOKEN
npm install
npx tsx server.ts
```

Backend runs on `http://localhost:3000`.

### Desktop client (Windows)

```bash
cd Ruby-Windows
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
pip install PySide6 keyring platformdirs faster-whisper

python app.py
```

First launch shows the auth screen — sign up with email or use Google OAuth. After that the main window opens and Ruby starts listening.

### Browser extension (optional, but needed for any web-page command)

1. Open `chrome://extensions/`
2. Enable Developer Mode
3. Load unpacked → select `ruby-browser-extension/`
4. Pin it. The popup shows whether it's connected to the desktop client.

## API keys you need

- **Groq** (free, generous limits) — https://console.groq.com/keys
- **Supabase** (free tier) — https://supabase.com — create a project, grab the service-role key, run the migration in `ruby-api/supabase/`
- **Tavily** (free tier) — https://tavily.com — for web-search fallback
- **Upstash Redis** (free tier) — https://upstash.com — for auth rate limiting

No credit card required for any of them at this scale.

## Project layout

```
Ruby/
├── Ruby-Windows/              Python desktop client
│   ├── app.py                 main orchestrator + intent router
│   ├── voice_input.py         mic capture, VAD, transcription
│   ├── voice_output.py        edge-tts queue, generation counter, native voices
│   ├── ui_elements.py         UIA scan + strict/loose matcher
│   ├── overlay.py             transparent cursor overlay
│   ├── step_watcher.py        low-level mouse hook + action gating
│   ├── recorder.py            click → element snapshot → routine
│   ├── video_learner.py       yt-dlp + transcription + step extraction
│   ├── selection.py           clipboard + screenshot → LLM
│   ├── memory.py              knowledge base + routines
│   ├── auth.py                Supabase auth client + keyring storage
│   ├── sync.py                routine cloud sync
│   ├── browser_bridge.py      HTTP server for the browser extension
│   ├── agents/                planner, executor, critic, search
│   └── gui/                   PySide6 windows + dialogs
│
├── ruby-api/                  TypeScript backend
│   ├── server.ts              Express bootstrap
│   ├── api/                   route handlers
│   └── lib/                   groq, supabase, tavily, auth, ratelimit, validate
│
├── ruby-browser-extension/    Chrome/Edge/Brave/Firefox MV3 extension
│
└── ruby-landing/              static landing page
```

## Things it doesn't do (yet)

- Drag-and-drop, keyboard shortcuts, right-click menus aren't recorded — clicks only.
- Electron apps (VS Code, Discord, Slack, Figma) have spotty accessibility trees. Replay accuracy drops to roughly 70% there vs ~95% on native apps.
- Silent tutorials don't work — the video learner needs narration.
- macOS isn't built yet. The plan is in the brief docs but it's not a small port (UIA → AX, Win32 hooks → CGEventTap, NSWindow overlay).
- English voice input only.

## License

Private. Don't redistribute.
