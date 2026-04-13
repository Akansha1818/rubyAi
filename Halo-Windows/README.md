# Halo — Windows & Linux Desktop App

Electron app with Python sidecar for voice-driven AI cursor guidance.

## Architecture

- **Electron** — Transparent overlay window, system tray, IPC
- **Python Sidecar** — Voice input (faster-whisper), TTS (edge-tts), screenshots (mss), active window detection

## Prerequisites

- Node.js 20+
- Python 3.11+
- npm

## Setup

```bash
cd Halo-Windows

# Install Electron dependencies
npm install

# Install Python dependencies
cd python-sidecar
pip install -r requirements.txt
cd ..
```

## Development

```bash
# Start in dev mode (runs Python sidecar directly, no PyInstaller needed)
npm run dev
```

## Build for Windows

```bash
# Build Python sidecar binary
cd python-sidecar
pip install pyinstaller
pyinstaller --onefile --name halo-brain main.py
cp dist/halo-brain.exe ../resources/
cd ..

# Build Electron installer
npm run build:win
# Output: build/Halo-Setup.exe
```

## Build for Linux

```bash
# Build Python sidecar binary
cd python-sidecar
pip install pyinstaller
pyinstaller --onefile --name halo-brain main.py
cp dist/halo-brain ../resources/
cd ..

# Build Electron AppImage + .deb
npm run build:linux
# Output: build/Halo.AppImage, build/halo.deb
```

## Configuration

The backend URL defaults to `https://halo-api.vercel.app`. Override with:

```bash
HALO_BACKEND_URL=http://localhost:3000 npm run dev
```

## Voice Commands

| Command | Action |
|---------|--------|
| "Halo, go to [X]" | Move guide cursor to element X |
| "Halo, how do I [task]" | Step-by-step guidance mode |
| "Halo, next step" | Advance to next step |
| "Halo, stop" | Hide guide cursor |
| "Halo, retry" | Retake screenshot and retry |
| "Halo, where is [X]" | Same as "go to" |
| "Halo, what's on screen" | AI describes visible UI elements |

## Linux Notes

- **X11**: Works out of the box
- **Wayland**: Ozone platform auto-detection enabled. Requires `xdotool` or KDE/GNOME dbus for window detection
- Distributed as `.AppImage` (no install) or `.deb`
