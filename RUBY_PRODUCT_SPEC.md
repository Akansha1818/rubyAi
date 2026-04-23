# Ruby — Full Product Specification

## What Ruby is, in one sentence

Ruby is a voice-driven desktop assistant that watches your screen, listens when you speak, and guides you through any workflow by pointing a glowing cursor at the right UI element and waiting for you to click it — hands-free, with an accompanying pill label that says what to do next.

---

## The core loop (how a user interacts with Ruby, moment to moment)

A user installs Ruby, signs in, and it runs silently in the background. They're in Word, staring at a menu they don't recognize. They say: *"Ruby, how do I insert a table?"*

Ruby's cursor animates to the Insert tab. A pink pill appears next to it saying "Insert tab." The user clicks it. The cursor immediately glides to the Table button. Pill: "Table." They click. The cursor moves into the dropdown menu. Pill: "Choose 3 by 3." The user clicks. Done. Ruby says "All set" and the cursor fades out.

That's the loop: **voice command → LLM-planned steps → animated cursor points at each element → user clicks → cursor advances → done.**

Ruby never clicks for the user. It points, waits, advances. This is a safety and trust choice — the user stays in control.

---

## The three ways users teach Ruby new behaviors

### 1. Live guidance (the example above)
User asks a question in plain English. Ruby scans the current app's UI tree, sends the element names plus the question to a planning LLM, gets back an ordered list of steps, animates through them.

### 2. Recording their own routine
User says *"Ruby, record my design-handoff routine."* Ruby says "Recording in Figma. Do it now. Say 'stop recording' when done." The user clicks through their workflow — File menu, Export, PNG, select folder, Save. Each click is captured with the element's label AND the exact screen coordinates. User says "stop recording." Ruby saves the routine and asks *"I saved your routine. Is 'design-handoff routine' a good name, or should I rename it?"* If they say "good" it keeps the name; if they say "rename" a dialog opens where they can type OR dictate the new name.

Later, the user says *"Ruby, do my design-handoff routine"* and it replays the saved routine click-by-click, using the element labels (not the raw coordinates) so the routine survives window moves, resolution changes, and small UI updates. Coordinates are kept as a fallback.

### 3. Learning from a YouTube tutorial
User copies a short Word/Figma/Gmail tutorial URL, then says *"Ruby, watch this video and save it as my export flow."* Ruby downloads the audio, transcribes the narration, extracts the ordered UI steps from what the narrator says, and saves it as a routine. Same rename prompt at the end. Later replays work like any other routine.

Users can also paste the URL into the "Learn" tab in the main window instead of using voice — same pipeline.

---

## The full voice command surface

Wake word is **"Ruby"** (also accepts "Hey Ruby"). Once Ruby is in an active session, the user doesn't need to say the wake word again for follow-ups.

| Command | What happens |
|---|---|
| "Ruby, how do I [task]" / "Ruby, [do something]" | Live guidance — scans UI, plans steps, animates cursor |
| "Ruby, do my [routine name]" / "run my [X]" / "play my [X]" | Replays a saved routine |
| "Ruby, record my [routine name] routine" / "watch me do my [X]" | Starts recording clicks in the current app |
| "stop recording" | Saves the in-progress recording + fires rename prompt |
| "Ruby, watch this video and save as [routine name]" | Pulls URL from clipboard, downloads, transcribes, extracts steps |
| "stop" / "cancel" | Cancels anything currently in progress |
| "next" / "skip" | Force-advances past a step if Ruby's waiting |
| "Ruby, mute" | Pauses listening |

After saving a new routine (from recording or video learning), Ruby asks *"Is [name] a good name, or should I rename it?"* The user's next utterance is routed into a pending-rename state:
- "good" / "keep" / "yes" / "that's fine" → keeps the name.
- "rename" / "change name" → opens the rename dialog with voice-dictation support.

If the user gives a totally unrelated command during that moment (like "Ruby, open Chrome"), Ruby treats it as a new command and silently drops the rename prompt.

---

## The main window — the GUI control panel

Cream-colored, Wispr Flow-inspired aesthetic. Serif display headlines, sans-serif body. Purple accent color. Bundled fonts so it looks identical on every machine. Fixed sidebar on the left, content stack on the right. Window title "Ruby", minimum 860×580, default 1040×680.

### The sidebar (220px fixed width, runs the full height)

Top to bottom:

- **Brand row** — the Ruby logo glyph (SVG) + "Ruby" wordmark in serif.
- **Avatar chip** — visible only when signed in. Small circle with the user's first initial, full email next to it.
- **Navigation** — five items: **Home**, **Routines**, **Learn**, **Settings**, **Help**. Active item has a small purple dot and bolder text. Clicking Settings opens a modal (not a page switch).
- **Spacer** (stretches to push the bottom cluster down).
- **Status line** — muted text that reflects current state:
  - `○ Say 'Ruby' to start` (idle)
  - `● Active — speak any command` (session running)
  - `○ Mic muted — click Unmute to resume` (manual mute)
- **Start / Stop buttons** — side by side. ▶ Start activates the session without the wake word (same as saying "Ruby"). ■ Stop fully ends the session and the status line goes back to idle.
- **Mute mic button** — only visible while a session is running. Click once to pause the microphone stream (label flips to `🔇 Unmute mic`), click again to resume. Hidden whenever the session is stopped.

### Home tab

- Large serif headline: *"Hey, get back into the flow."*
- Hero row (two cards side by side):
  - **Dark card** with the headline *"Speak. Ruby remembers."* subtitle about recording routines, and a "Get started" button that switches to the Routines tab.
  - **Stat card** with two big numbers: total routines and total plays across all routines.
- Section label: **TODAY**.
- A white card listing the 5 most recently-created routines. Each row shows the routine display name, the app name, and a "N plays" counter. Subtle dividers between rows. When there are no routines, the card shows a muted line: *"No routines yet. Say 'Ruby, record my <name> routine' to teach Ruby one."* with comfortable breathing room around the text (never flush to the card edge).

### Routines tab

- Headline "Your routines."
- Search field (right-aligned) that filters routines live by display name, internal name, or app.
- Single white card containing every routine as a row. Each row displays:
  - The display name
  - The app it belongs to
  - The play count
  - Action buttons: **▶ Play**, **✏ Rename**, **🗑 Delete**
  - Right-click context menu: Play, Rename, Delete, Re-record
- Hover highlights each row subtly.
- Clicking Play runs the routine (same path as voice "do my X").
- Clicking Rename opens the rename dialog — supports typed input OR clicking a mic icon to dictate the new name.
- Clicking Delete asks for confirmation, then removes the routine locally and from the cloud.
- **The routines UI never shows internal step data.** No step count, no coordinates, no element labels. That information stays hidden by design — users see name, app, and plays only.

Empty state: centered muted text: *"No routines yet. Say 'Ruby, record my <routine name>' to teach Ruby one."*

### Learn tab

- Serif headline: *"Learn from a tutorial video."*
- Subtitle explaining the flow.
- White card with:
  - A **Routine name** text field.
  - A **Video URL or local path** field with a **Paste** button that pulls from the clipboard.
  - Optional status/error label (hidden by default, red text on error, green text on success).
  - A **Start learning** button.
- Purple tips card underneath with bullets about what works (narrated tutorials, <15 min clips, can trigger from voice too).

When the user clicks Start learning:
- Validates both fields are filled, shows an inline error otherwise.
- Kicks off video learning in the background.
- Status flips to green: *"Learning '[name]' — this may take a minute. I'll tell you when I'm done."*
- Start button disables for 60s so the user doesn't double-fire.
- When the routine actually lands in memory, the status flips again: *"Routine '[name]' saved. You can say 'Ruby, do my [name]' to replay it."* Fields clear. Button re-enables.

### Help tab

Scrollable list of cards:

**Card 1 — Voice commands.** Serif heading. A table-like listing of every voice command with the trigger phrase on the left and a plain-English description on the right. Footer tip: *"Ruby runs alongside your screen. Speak naturally — you don't need to say 'Ruby' before every follow-up."*

**Card 2 — Browser extension.** Explains why it's needed (for commands that read web pages, like "summarize this article"). Three install buttons — Chrome/Edge/Brave/Arc, Firefox, Safari (disabled, "coming soon"). Below them, a **live-updating status row** that polls every 5 seconds:
- Green dot + *"Connected — Ruby can see your browser"* if the extension is posting page data.
- Grey dot + *"Not detected"* otherwise.

### Settings (opens as a modal, not a tab)

Sidebar + stacked content pages. Sidebar sections:

**SETTINGS**
- Voice
- Guidance

**ACCOUNT**
- Account

Footer of the sidebar: "Ruby v1.0.0" version tag.

**Voice page:**
- **Microphone sensitivity** slider (200–1500) — lower = mic captures quieter speech.
- **Recording sensitivity** slider (800–3000) — stricter threshold used during recording and video-learning modes to reject ambient noise.
- **TTS voice** dropdown — cycles through a handful of edge-tts voice names (Aria, Jenny, Guy, Sonia, Ryan, Natasha).
- **TTS speed** slider (-50% to +50%). Defaults to +30%.

Every control writes live — the next time Ruby speaks or listens, the new setting is in effect. No restart, no Save button needed for voice settings.

**Guidance page:**
- **Click radius** slider (40–200 px) — how close the user has to click to a target for Ruby to count it as "done."
- **Text-input advance** slider (1.0–4.0 seconds) — how long to wait after typing stops before advancing to the next step.
- **Vision fallback** toggle — when ON, if Ruby can't find an element via the UI tree, it takes a screenshot and asks a vision LLM. When OFF, it skips that and just fails the step.
- **Browser page context** toggle — when ON, Ruby uses the active browser tab's URL + title to ground page-aware commands. When OFF, the browser is treated like any other app.

**Account page:**
- **Email** (read-only)
- **Profile picture** (purple circle with the user's initial — placeholder)
- **Sign out** button — signs out cleanly and returns the user to the auth screen without quitting the app.
- **Delete all my data** button (red outline) — double-confirmation dialog, then wipes every routine locally + in the cloud. Irreversible.
- **Save** button (lower right) — persists settings to disk (most already auto-save, but this is a visual confirmation).

---

## Authentication flow

Shown on first launch if there's no cached session. Wispr Flow-inspired split-screen: 6:5 columns, cream left + dark gradient right.

### Left column — the form

- Ruby logo glyph + wordmark at the top.
- Serif headline: *"Let's get you started"* (signin) / *"Create your account"* (signup).
- Subtitle: *"Use your voice to drive any app on your Mac or PC."*
- **Email** field.
- **Password** field with an eye icon on the right edge that toggles between visible/hidden.
- **Confirm password** field (signup only) — hidden in signin mode, shown when the user clicks "Create one."
- Inline red error label (hidden until there's an error).
- **Primary button**: "Sign in" / "Create account" — dark background, white text, full width.
- Right-aligned **"Forgot password?"** link (visible only in signin mode).
- "or" divider.
- **Continue with Google** button — white background, proper 4-color Google G icon, opens the system browser for OAuth.
- Centered link at the bottom: *"Don't have an account? Create one"* (signin) / *"Already have an account? Sign in"* (signup).
- Centered ToS line: *"By signing up, you agree to our Terms of Service and Privacy Policy."*

### Right column — the animated hero

- Dark gradient background.
- Serif overlay headline: *"Just speak, and get things done."*
- A **hand-drawn animated illustration** underneath — a faux app-window mockup with traffic-light dots, six horizontal grey "document lines," a purple Ruby cursor that travels between three of those lines continuously. The cursor pulses when it "dwells" on a target, glides with eased animation between them, and the target line turns purple when the cursor lands. A soft purple glow breathes in the background behind the mockup. A twinkling 4-point sparkle in the top-right corner. Nothing interactive — just a loop communicating "Ruby points at things, you click them."
- Muted subtitle below: *"Ruby watches your screen and guides you through any workflow — hands-free."*
- 4-dot carousel indicator at the bottom (placeholder for future product-tour slides).

### Signin failure modes (specific error messages, not a generic "invalid credentials")

- **No account** with that email → *"No account found for this email. Click 'Create one' to sign up."*
- **Account signed up via Google, user tried password** → *"This email signed up with Google. Use the 'Continue with Google' button instead."*
- **Wrong password** → *"Incorrect password. Try again or reset your password."*
- **Email not verified yet** → doesn't show an error; automatically pivots to the OTP entry screen (described below).

### Signup flow with email verification

After a successful signup, the left column swaps to an **OTP entry screen**:
- Back arrow at the top-left (returns to signup form).
- Serif headline: *"Check your email."*
- Subtitle: *"We sent a 6-digit code to **user@email.com**. Enter it below to finish creating your account."*
- **6 single-digit boxes** in a row. Typing auto-advances to the next box. Backspace on an empty box jumps to the previous box and selects its content. Pasting a 6-digit code fills all six at once.
- Error label (hidden until there's a problem).
- **Verify and continue** button. When all 6 digits are filled, it auto-submits without a click.
- **Didn't get it? Resend code** link at the bottom center. After clicking: 30-second cooldown countdown on the button label, then becomes clickable again.

On successful OTP verification → signed in, main window opens.

### Signup email address conflicts

If the user tries to sign up with an email that already exists:
- Existing email account (with password) → *"An account with this email already exists. Try signing in instead."*
- Existing Google OAuth account → *"An account with this email already exists via Google. Use the 'Continue with Google' button to sign in."*

### Forgot-password flow

When the user clicks "Forgot password?" on the signin form, the left column swaps to a **two-stage screen**:

**Stage 1 — enter email:**
- Back arrow at the top.
- Serif headline: *"Forgot your password?"*
- Subtitle asking for the email.
- Email input.
- **Send reset code** button.

If the email belongs to a Google-only account → red inline error: *"This account was created with Google. Use the 'Continue with Google' button to sign in — there's no password to reset."* The user never advances to stage 2.

Otherwise (email exists with password, OR doesn't exist at all) → stage 1 still advances to stage 2 (anti-enumeration).

**Stage 2 — enter code + new password:**
- Serif headline: *"Reset your password."*
- Subtitle: *"We sent a 6-digit code to **email@example.com**. Enter it below along with your new password."*
- **Verification code** field (single line, 6 digits, letter-spaced so it reads as spaced-out digits).
- **New password** field with the same eye toggle as the main signin form.
- Error label.
- **Reset password and sign in** button — on success, signs the user in with the new password and drops them into the main window.
- **Didn't get it? Resend code** link with 30s cooldown.
- Back arrow at the top returns to the signin form.

### Google OAuth handoff

Clicking "Continue with Google" opens the system default browser, lets Google handle auth, then returns the user to Ruby automatically. The user sees a brief "You're signed in to Ruby. You can close this tab." page with auto-close JS. Ruby picks up the session via a one-shot local callback server.

### Session persistence + signout

After a successful sign-in, the refresh token is saved to the OS credential store (Keychain on macOS). On next launch the auth screen is skipped entirely — Ruby goes straight to the main window. Works offline: if there's no network but the token is cached, the user still gets into the app; the "connected" features silently degrade until connectivity returns.

Signing out (Settings → Account → Sign out) closes the main window and reopens the auth window **without quitting the process** — voice + overlay stay alive during the transition.

---

## The overlay (the pink cursor and pill)

The signature visual of Ruby. Floats above every application, always on top, click-through so the user's clicks pass through to the real UI underneath.

**Cursor:** a small, sharp, triangular pink arrow (`#FF1E80` fill, white outline), tilted up-left like a classic pointer. Tip is the anchor point — that's where Ruby is "pointing." Glides with eased animation between positions (never teleports). A soft pink halo sits behind the cursor.

**Pill:** a hot-pink rounded label that sits next to the cursor with the step description in white Instrument Sans text ("Click File menu," "Select Insert Table," etc.). Small gap between the cursor tail and the pill — they never visually fuse.

**Loading pulse:** before every step transition and while Ruby's figuring out where an element is, the pill gently pulses its alpha (breathes at ~1 Hz). Confirms Ruby is working, not stuck.

**Error state:** if an element genuinely can't be found, the pill flips to red with an error message for 3 seconds before auto-clearing.

**Fades in/out:** smoothly appears when a step starts, hides when guidance ends.

---

## Recording & replay — the details that matter

**While recording:**
- The mic stays ON with a stricter sensitivity threshold (so random ambient noise doesn't trigger stop). Only "stop recording" and "stop" are detected via an LLM classifier — other utterances are ignored.
- Every left-click the user makes is captured. Ruby scans the UI tree and finds the element whose center is closest to the click (within ~30 px). Records the element's label, the window title, AND the raw click coordinates (the coords are kept as a safety fallback for replay, in case the label renames later).
- No other input is captured. No drags, no right-clicks, no scrolling, no keyboard shortcuts. Explicit scope limit for v1.

**At replay time:**
- Ruby brings the target app to the foreground.
- For each step, Ruby re-scans the LIVE UI and tries to find an element matching the stored label (not a coordinate lookup).
- If the label match fails, vision fallback can take over (if the setting is on).
- If that fails, it falls back to the stored raw coordinates as a last resort.
- This is why routines survive resolution changes, window moves, and minor UI updates.

**Video-learned routines** are flagged "strict" — they match by label only (no coordinates were ever recorded), so electron apps with messy element trees may have ~70% accuracy vs ~95% on native apps. The user is warned in the tips card on the Learn tab.

---

## The browser extension (optional, for web-aware commands)

Users install it from Chrome Web Store / Edge Add-ons / Firefox Add-ons. Once installed, when they're on a web page and give a command like "Ruby, summarize this article," the extension silently posts the active tab's URL + title to a local HTTP endpoint on the user's machine. Ruby uses that as page context when planning steps.

The extension is **not required** — Ruby works without it, but commands that need web context (anything mentioning "this page," "this article," "the current tab," etc.) degrade gracefully without it.

**Detection + prompt:** if the current app is a browser AND the command has web-context keywords AND the extension isn't detected (nothing posted in the last 10 seconds) → Ruby pops a dialog:

> 🧩 **One more thing.** To read the current web page, Ruby needs the Ruby browser extension installed. It's quick — one click to install, and Ruby will automatically pick up where you left off.
>
> [ Install for Chrome ↗ ]
> [ Install for Edge ↗ ]
> [ Install for Firefox ↗ ]
> Safari support is coming in a future update.
>
> Already installed? Make sure it's enabled on this tab, then try again.
>
> [Dismiss]

The browser the user is actually in gets its button highlighted. After a successful install the primary button changes to "I've installed it — try now" which re-runs detection.

Users can suppress this dialog permanently from Settings → Guidance → turning off Browser page context.

---

## Data model — what lives where, from a user perspective

### Local (on the user's machine)
- **Knowledge base** — routines, per-element memory, learned vocabulary, session logs.
- **Settings** — all the preferences from the Settings modal.
- **Caches** — alias cache (LLM-generated label variants), plan cache (30-day TTL), vision cache (browser-only page descriptions). All persist across restarts to make repeat guidance instant.
- **Sync outbox** — pending cloud writes when the user is offline.

### Cloud (Supabase-backed, via the shared backend)
- User profile (email, last active timestamp)
- Routines — pulled on launch, pushed on every local change

### Keychain
- Supabase refresh token (service name: "ruby")

### Offline behavior
- Full app works offline except:
  - First-time signin (needs to talk to the backend)
  - Voice transcription (Groq Whisper)
  - LLM planning (Groq)
  - Tavily web search (only used for a few named web apps)
- Everything else — the GUI, routine replay, saved element memory, settings — works offline.

### Cross-device sync
- Users sign in on their desktop and laptop. Routines sync last-write-wins on `updated_at`. Edits on one device propagate to the other on next launch.

---

## Accuracy & reliability features the user feels but doesn't see

**Element matching is layered.** When Ruby looks for a target like "Insert Table":
1. First tries an exact label match on the scanned UI tree.
2. Then tries a small static dictionary of common variants (e.g. Office ribbon aliases).
3. Then asks an LLM "what are other names for this?" one time, caches the answer forever, retries.
4. Then does fuzzy word-overlap matching with a majority-overlap rule (≥50% shared real words, both directions) and a penalty for colon-delimited labels.
5. If the app is a browser, vision describes each target and the description is re-matched against the live DOM (never trusts vision coordinates because they drift across screen sizes).
6. Only after all that fails does Ruby show "element not found" and auto-skip on the next click.

**Mid-navigation detection for browser apps.** If the DOM scan count drops suddenly (page navigating) or the URL changes, Ruby waits up to 3.5 seconds for the page to settle before trying to find the next element.

**Semantic similarity guard.** If vision suggests a target name that's nothing like what the planner asked for (e.g. planner said "Contact and basic info" but vision returned "Me"), Ruby rejects the vision result and keeps looking.

**Cache staleness check.** Cached element coordinates are only trusted if a freshly-scanned element still sits within 60 px of them AND shares a label word. Otherwise the cache entry is thrown out.

**Parallel speech + animation.** For non-intro steps, Ruby speaks the step text while simultaneously animating the cursor — they happen at the same time so the user doesn't wait for speech to finish before seeing the pointer move.

---

## The rename dialog (used in three places)

Opens when the user renames a routine (from the card, from voice after recording, from voice after video-learn). Simple modal:

- Title: "Rename routine" or "Name this routine"
- Text field prefilled with the current name (rename) or empty (new recording)
- 🎙 **Dictate** button next to the field — click it, speak the new name, the mic routes the next transcript into the field instead of dispatching as a command. Press Escape to cancel dictation.
- OK / Cancel buttons.
- Inline error if the new name conflicts with an existing routine.

---

## Permissions (macOS)

On first launch Ruby needs four system permissions. All four are requested the first time they're needed, not upfront, so the user isn't faced with a wall of dialogs before trying the app.

- **Microphone** — for voice input.
- **Accessibility** — to read the UI tree of other apps.
- **Input Monitoring** — to detect when the user actually clicks during recording and replay.
- **Screen Recording** — for the vision fallback when UI scans fail.

If any are missing, Ruby shows a yellow banner on the Home tab that deep-links to the relevant System Settings pane. Some permissions (Accessibility, Input Monitoring) require a Ruby restart after being granted — the banner says so explicitly.

---

## What Ruby does NOT do (intentional scope limits for v1)

- Doesn't click for the user. It points; the user clicks.
- Doesn't record drags, right-clicks, keyboard shortcuts, or scroll during recording.
- Doesn't work for silent tutorials (needs narrator voice to learn from a video).
- Doesn't support Safari yet (no browser extension for it).
- Doesn't have a team/shared-routines feature. Every account's routines are private.
- Doesn't have account recovery beyond the forgot-password OTP flow.
- Doesn't do background analytics, telemetry, or data collection beyond "last active" timestamp.

---

## The overall product feel

Calm, editorial, typographic. Serif display + clean sans body. Cream and dark surfaces. One bright accent (purple in the UI, hot pink in the overlay cursor). Animations are slow, eased, confident. The pill never flashes or jitters. The cursor never teleports. Ruby speaks in short, warm sentences — *"Done."* *"I saved your routine. Is 'design routine' a good name?"* *"Take your time, I'm still here."* — never robotic, never chatty.

It feels like a polite assistant that stands next to you, not a chatbot that interrupts you.

---

That's Ruby — everything it does, everything it shows, everything a user can do with it. Build it natively for macOS using whatever stack fits the platform best. Shared backend routes, shared data schemas, shared routines across devices. Same product, native OS.
