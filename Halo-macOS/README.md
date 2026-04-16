# Halo — macOS App

Native Swift + SwiftUI app for voice-driven AI cursor guidance on macOS.

## Requirements

- macOS 13 Ventura or later
- Xcode 15+
- Swift 5.9+

## Setup

```bash
cd Halo-macOS
open Halo.xcodeproj
```

Build and run from Xcode (Cmd+R).

## Architecture

- **SwiftUI** — Overlay window, onboarding, step labels
- **Speech Framework** — On-device wake word detection + speech recognition
- **AVSpeechSynthesizer** — Offline text-to-speech
- **ScreenCaptureKit** — Screenshot capture for UI element detection
- **Accessibility API** — Active window/app detection

## Permissions Required

On first launch, the onboarding flow requests:

1. **Microphone** — For voice commands
2. **Speech Recognition** — For on-device transcription
3. **Screen Recording** — For ScreenCaptureKit screenshots
4. **Accessibility** — For detecting active windows

## Building for Distribution

```bash
# Build release
xcodebuild -project Halo.xcodeproj \
  -scheme Halo \
  -configuration Release \
  -derivedDataPath build \
  -destination "platform=macOS" \
  build

# Create DMG
hdiutil create -volname "Halo" \
  -srcfolder "build/Build/Products/Release/Halo.app" \
  -ov -format UDZO build/Halo.dmg
```

## Code Signing & Notarization

For public distribution:

```bash
# Sign
codesign --deep --force --verify --verbose \
  --sign "Developer ID Application: YOUR_NAME" \
  build/Build/Products/Release/Halo.app

# Notarize
xcrun notarytool submit build/Halo.dmg \
  --apple-id YOUR_APPLE_ID \
  --team-id YOUR_TEAM_ID \
  --password YOUR_APP_PASSWORD \
  --wait

# Staple
xcrun stapler staple build/Halo.dmg
```

## Voice Commands

| Command | Action |
|---------|--------|
| "Halo, go to [X]" | Move guide cursor to element X |
| "Halo, how do I [task]" | Step-by-step guidance mode |
| "Halo, next step" | Advance to next step |
| "Halo, stop" | Hide guide cursor |
| "Halo, retry" | Retake screenshot and retry |
| "Halo, what's on screen" | Describe visible UI elements |

## Folder Structure

```
Halo-macOS/
├── Halo.xcodeproj
├── GuideCursor/
│   ├── App/            — Entry point, AppDelegate, status bar
│   ├── Overlay/        — NSWindow overlay, SwiftUI cursor view, animations
│   ├── Voice/          — Speech recognition, TTS
│   ├── Vision/         — ScreenCaptureKit, backend vision client
│   ├── Brain/          — Command handler, backend client, fuzzy matcher
│   ├── AppDetector/    — NSWorkspace + Accessibility API
│   ├── Onboarding/     — First-launch permission flow
│   └── Info.plist
```
