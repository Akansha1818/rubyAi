"""User-facing limitations shown in the GUI Help tab.

Edit this file to update what the Limitations card displays.
It is NOT surfaced anywhere else — no README, no docs site.
"""

LIMITATIONS: dict[str, list[str]] = {
    "Voice input": [
        "English only in v1.",
        "Noisy rooms (>60dB background) degrade accuracy.",
        "Whispered speech may miss the lead word — lower the mic threshold in Settings.",
        "Don't give Ruby commands while talking to other humans — it will try to act on them.",
    ],
    "Tutorial videos": [
        "Silent tutorials don't work. Ruby learns from the narrator's voice, not the video frames.",
        "Mumbled or heavily-accented narration lowers accuracy.",
        "Videos longer than ~30 minutes get chunked — expect 30-60 seconds of processing per 10 minutes of video.",
        "YouTube Shorts / TikToks / Reels are usually too brief.",
        "Private, age-gated, or region-locked videos won't download.",
        "Paid courses (Coursera, Udemy, LinkedIn Learning, etc.) are not supported.",
        "Non-English narration may mislabel UI elements.",
        "ffmpeg must be installed on your system (Ruby bundles imageio-ffmpeg so this usually just works).",
    ],
    "Routine replay": [
        "Re-record if a button's label changes between recording and replay.",
        "Electron apps (VS Code, Discord, Slack, Figma) have incomplete accessibility trees — expect ~70% replay accuracy vs ~95% for native apps.",
        "Replay points and waits — Ruby does not click for you in v1. This is a safety constraint.",
        "Dynamic menus that take >2 seconds to populate may cause Ruby to proceed before they're ready.",
    ],
    "Recording": [
        "Captures mouse clicks only in v1. Drag-and-drop, keyboard shortcuts, right-click menus, and scroll are not recorded.",
        "Stores your actual click coordinates as a safety fallback — works as long as the window is in roughly the same position on replay.",
        "Electron apps that don't expose a UI tree will record coordinates only, so those clicks replay at the same screen position.",
    ],
    "Browser context": [
        "The Ruby browser extension is required for any command that reads page content.",
        "Supported browsers: Chrome, Edge, Brave, Arc, Firefox.",
        "Safari is not supported in v1 — Safari extensions need a separate Xcode build and notarization, planned for a future update.",
        "The extension doesn't see deeply-nested shadow DOMs. Complex SPAs may return partial context.",
        "Incognito / private windows require you to enable the extension in private browsing mode explicitly.",
        "Some sites block extensions entirely (banking, government). Ruby can still navigate them but won't read their content.",
    ],
    "Permissions": [
        "macOS needs Accessibility, Input Monitoring, Microphone, and Screen Recording permissions. Ruby shows a banner when any are missing.",
        "First permission grant on macOS may require a Ruby restart — Apple's AX API caches the check at process start.",
        "Windows needs only microphone permission.",
    ],
    "Account & sync": [
        "Routine cloud sync is last-write-wins. If you edit the same routine on two devices while offline, the more recent edit wins silently.",
        "First-time sign-in requires connectivity. Subsequent launches work offline via the cached session.",
        "Delete is permanent — no trash or recovery in v1.",
        "No shared or team routines in v1. Every account's routines are private.",
    ],
    "Voice model & cloud": [
        "Ruby uses Groq's whisper-large-v3 via ruby-api. If Groq is down, live transcription stops — there's no local Whisper fallback in v1.",
        "No BYOK (bring your own key). All API keys are managed by ruby-api.",
    ],
}
