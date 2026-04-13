# Halo

Voice-driven desktop assistant. User says *"Halo, add a table in Word"* — Halo scans the UI, plans steps via LLM, points a glowing orange cursor at each element, waits for the user to click, then advances.

Also learns routines from:
- **Recording** the user's clicks (*"Halo, record my figma routine"*)
- **Watching YouTube tutorials** (*"Halo, watch this tutorial and save it as my export flow"*)

Replays routines hands-free (*"Halo, do my figma routine"*).

## Status

- **Windows** — working. All features implemented in [Halo-Windows/](Halo-Windows/).
- **macOS** — not started. See [MAC_PORT_BRIEF.md](MAC_PORT_BRIEF.md) for the handoff plan.
- **Backend** — TypeScript Express server in [halo-api/](halo-api/), shared between platforms.

## Architecture

```
Halo/
├── Halo-Windows/           # Python desktop client (Windows)
│   ├── app.py              # Main orchestrator
│   ├── ui_elements.py      # UI Automation (pywinauto)
│   ├── overlay.py          # Transparent cursor overlay (pygame + Win32)
│   ├── step_watcher.py     # Low-level mouse hook
│   ├── video_learner.py    # YouTube → Whisper → LLM → routine
│   ├── memory.py           # Knowledge base + learned vocabulary
│   ├── agents/             # 5 agents: planner, executor, critic, memory, search
│   └── requirements.txt
│
├── Halo-Mac/               # (To be created — see MAC_PORT_BRIEF.md)
│
├── halo-api/               # TypeScript backend (Express + Groq + Gemini)
│   ├── server.ts
│   ├── api/
│   │   ├── parse-command.ts     # Voice command → intent
│   │   ├── steps.ts             # Task → ordered UI steps
│   │   ├── search-steps.ts      # Expert fallback
│   │   ├── video-steps.ts       # Tutorial transcript → steps
│   │   ├── vision-step.ts       # Frame → UI element label
│   │   ├── vision.ts            # Screenshot → element list
│   │   ├── resolve-conflict.ts  # Duplicate routine resolution
│   │   └── classify-stop.ts     # Exclusive-mode stop detection
│   └── package.json
│
└── MAC_PORT_BRIEF.md       # Handoff plan for macOS port
```

## Setup — Windows

1. **Clone the repo**
   ```
   git clone https://github.com/YOUR_USERNAME/halo.git
   cd halo
   ```

2. **Set up the backend**
   ```
   cd halo-api
   cp .env.example .env
   # edit .env and add your Groq + Gemini keys
   npm install
   ```

3. **Set up the Windows client**
   ```
   cd ../Halo-Windows
   pip install -r requirements.txt
   pip install yt-dlp imageio-ffmpeg
   ```

4. **Run it** (in two terminals)
   ```
   # terminal 1 — backend
   cd halo-api
   npx tsx server.ts

   # terminal 2 — Halo client
   cd Halo-Windows
   python -u app.py
   ```

5. **Try it**
   Say: *"Halo, help me insert a table in Word"*

## Setup — macOS

Not yet. See [MAC_PORT_BRIEF.md](MAC_PORT_BRIEF.md).

## Getting API keys

- **Groq** (free): https://console.groq.com/keys
- **Gemini** (free): https://aistudio.google.com/apikey

Both have generous free tiers. No credit card required.

## How it works

Voice input (faster-whisper) → intent parsing (Groq llama-3.1-8b) → if it's a guide task, the planner scans the live UI and asks llama-3.3-70b to generate ordered steps → the executor moves the orange cursor to each element → the step watcher uses a low-level mouse hook to detect when the user actually clicks the target → then advances to the next step.

Routines are stored as a list of labels (not coordinates), so replay re-resolves each element against the live UI via fuzzy matching — works across resolutions and layout changes.

## License

Private. Don't redistribute.
