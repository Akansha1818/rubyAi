import type { VercelRequest, VercelResponse } from "@vercel/node";
import { groq } from "../lib/groq";
import { validateRequest } from "../lib/validate";

const MAX_TRANSCRIPT_CHARS = 8_000;

export default async function handler(req: VercelRequest, res: VercelResponse) {
  if (!validateRequest(req, res, ["transcript"])) return;

  const { transcript } = req.body as { transcript: string };
  const text = String(transcript || "").trim();
  if (!text) {
    return res.status(400).json({ kind: "other", detected_app: "", confidence: 0, reason: "Empty transcript" });
  }

  let sample = text;
  if (text.length > MAX_TRANSCRIPT_CHARS) {
    const head = Math.floor(MAX_TRANSCRIPT_CHARS * 0.55);
    const tail = MAX_TRANSCRIPT_CHARS - head - 20;
    sample = text.slice(0, head) + "\n[...truncated...]\n" + text.slice(-tail);
  }

  try {
    const completion = await groq.chat.completions.create({
      model: "llama-3.1-8b-instant",
      temperature: 0.0,
      max_tokens: 160,
      response_format: { type: "json_object" },
      messages: [
        {
          role: "system",
          content: `Classify a YouTube video transcript.

The user pasted a link. You must decide whether the video is a SOFTWARE
TUTORIAL (useful for extracting UI click steps) or something else
(music, vlog, podcast, movie clip, gameplay, news, reaction, interview,
etc.).

Respond with STRICT JSON only:
{
  "kind": "tutorial" | "music" | "vlog" | "podcast" | "movie" | "news" | "gameplay" | "reaction" | "interview" | "other",
  "detected_app": "<name or empty>",
  "confidence": <0..1>,
  "reason": "<one short sentence>"
}

Rules for "tutorial":
- The narrator is explaining how to do something in a piece of software
  (Word, Excel, Figma, VS Code, Photoshop, Blender, Notion, Airtable,
  a web app, a mobile app — anything).
- The transcript references UI elements: menus, buttons, tabs, fields,
  dialogs, keyboard shortcuts.
- Example phrases: "click the File menu", "go to Settings", "open the
  Layers panel", "type your email", "press Ctrl+C".

detected_app:
- If the transcript clearly names ONE software app that's the main subject
  (e.g. "In Figma, you can..."), put that name here.
- If it's a browser-based app (Gmail, Notion, Airtable), use the app name,
  NOT "browser".
- If uncertain or the video is about multiple apps, return "".

Examples:

Transcript: "In today's video I'll show you how to change the language
in Microsoft Word. First, click the Review tab. Then click Language,
then Language Preferences..."
→ {"kind":"tutorial","detected_app":"Word","confidence":0.98,"reason":"Narrator walks through Word UI step-by-step"}

Transcript: "Baby baby baby oh baby baby baby ohh I thought you'd always
be mine baby..."
→ {"kind":"music","detected_app":"","confidence":0.99,"reason":"Song lyrics, no UI content"}

Transcript: "So today I'm in LA at this new restaurant and the food is
amazing, the vibes are immaculate, my friend Sarah said..."
→ {"kind":"vlog","detected_app":"","confidence":0.95,"reason":"Personal travel/food vlog, no software content"}

Transcript: "Welcome to the news at 9. Today the senate voted on..."
→ {"kind":"news","detected_app":"","confidence":0.97,"reason":"News broadcast"}

Transcript: "Let's dive into the Figma auto-layout feature. Open the
design panel on the right side. Click the plus icon..."
→ {"kind":"tutorial","detected_app":"Figma","confidence":0.97,"reason":"Figma UI walkthrough"}

Transcript: "To export your image, go to File, then Export, then Export
As. Choose PNG."
→ {"kind":"tutorial","detected_app":"","confidence":0.9,"reason":"Generic UI walkthrough; no specific app named"}

Confidence:
- >= 0.85 for clear cases
- 0.6-0.85 when partially clear
- < 0.6 when ambiguous (give best guess + low confidence)`,
        },
        { role: "user", content: sample },
      ],
    });

    const raw = completion.choices?.[0]?.message?.content || "{}";
    let parsed: any = {};
    try {
      parsed = JSON.parse(raw);
    } catch {
      parsed = {};
    }

    const validKinds = new Set([
      "tutorial", "music", "vlog", "podcast", "movie",
      "news", "gameplay", "reaction", "interview", "other",
    ]);
    const kind = validKinds.has(String(parsed.kind || "").toLowerCase())
      ? String(parsed.kind).toLowerCase()
      : "other";
    const detected_app = String(parsed.detected_app || "").trim().slice(0, 60);
    const conf = typeof parsed.confidence === "number"
      ? Math.max(0, Math.min(1, parsed.confidence))
      : 0.0;
    const reason = String(parsed.reason || "").trim().slice(0, 240);

    return res.status(200).json({
      kind,
      detected_app,
      confidence: conf,
      reason,
    });
  } catch (error: any) {
    console.error("[classify-tutorial-content] failed:", error);

    return res.status(200).json({
      kind: "tutorial",
      detected_app: "",
      confidence: 0.0,
      reason: "classifier unavailable; proceeding without check",
    });
  }
}
