import type { VercelRequest, VercelResponse } from "@vercel/node";
import { groq } from "../lib/groq";
import { validateRequest } from "../lib/validate";

export default async function handler(req: VercelRequest, res: VercelResponse) {
  if (!validateRequest(req, res, ["transcript", "app_name"])) return;

  const { transcript, app_name, segments } = req.body as {
    transcript: string;
    app_name: string;
    segments?: Array<{ start: number; end: number; text: string }>;
  };

  // If the client sent Whisper segment-level timing, inline it so the LLM
  // can return a timestamp per step for frame extraction.
  const timingHint = segments && segments.length
    ? `\n\nSegment timestamps (seconds): ${segments
        .slice(0, 120)
        .map((s) => `[${s.start.toFixed(1)}s] ${s.text.trim()}`)
        .join(" ")}`
    : "";

  if (!transcript || transcript.trim().length < 20) {
    return res.status(200).json({ steps: [], target_elements: [] });
  }

  try {
    const completion = await groq.chat.completions.create({
      model: "llama-3.3-70b-versatile",
      messages: [
        {
          role: "system",
          content: `You extract UI actions from tutorial video transcripts. The tutorial is for the app "${app_name}". You MUST follow these rules EXACTLY:

1. Extract ONLY concrete clickable/typable actions the narrator performs. Ignore intros, outros, preamble, motivation, explanations, personal stories, and tangents.
2. Each step MUST be a short imperative action: "Click X", "Type X", "Press Ctrl+X", "Select X". Never narrate like "The user wants to...".
3. Each step MUST be under 40 characters.
4. Maximum 20 steps. If the tutorial has more, pick the most essential ones that form a working workflow.
5. Each step MUST have a target_element — the short name of the clickable thing (e.g., "File", "Export", "PNG", "Save button"). This is what will be matched against the live UI when the routine is replayed.
6. target_element should be ONE or TWO words max — the literal UI element name a screen reader would announce.
7. If a step has no target element (e.g., "wait 3 seconds"), skip it.
8. Return ONLY valid JSON with no markdown, no preamble, no explanation: {"steps": ["Click File"], "target_elements": ["File"], "timestamps": [12.4], "target_app": "Word"}
9. steps.length MUST equal target_elements.length AND equal timestamps.length.
10. timestamps[] is the approximate second (e.g. 12.4) in the video when the narrator describes each step. If segment timestamps are provided below, use them. If not, estimate based on the narration order (divide the tutorial into equal parts).
11. target_app is the name of the desktop application the tutorial is about (e.g. "Word", "Excel", "PowerPoint", "Figma", "Photoshop", "Visual Studio Code", "Brave", "Chrome", "Premiere Pro", "Blender"). Infer this from the narration (e.g. "in Microsoft Word, click..." → "Word"). The user-supplied app_name field below is just where the URL was copied from (often a browser) and should NOT be used unless the narration confirms it. If you cannot determine the target app, return target_app: "" (empty string).
12. If the transcript is not actually a tutorial (e.g., it's a vlog, review, or unrelated chatter), return {"steps": [], "target_elements": [], "timestamps": [], "target_app": ""}.

EXAMPLES:
Transcript: "Hey guys welcome back. Today I'll show you how to change language in Microsoft Word. [20s] First, click on the File menu in the top left. [28s] Then go to Options. [35s] Choose Language. [40s] And finally click OK."
Output: {"steps": ["Click File", "Click Options", "Click Language", "Click OK"], "target_elements": ["File", "Options", "Language", "OK"], "timestamps": [20, 28, 35, 40], "target_app": "Word"}

Transcript: "Today I'll show you how to export a PNG from Figma. First, click File menu. Then go to Export. Choose PNG. Click Export."
Output: {"steps": ["Click File", "Click Export", "Select PNG", "Click Export"], "target_elements": ["File", "Export", "PNG", "Export"], "timestamps": [10, 18, 25, 32], "target_app": "Figma"}

Transcript: "Welcome everyone. Figma is my favorite design tool. Let me tell you about my day..."
Output: {"steps": [], "target_elements": [], "timestamps": [], "target_app": ""}`,
        },
        {
          role: "user",
          content: `App: ${app_name}\n\nTranscript:\n"""\n${transcript.slice(0, 8000)}\n"""${timingHint}`,
        },
      ],
      temperature: 0.1,
      max_tokens: 1024,
    });

    const raw = completion.choices[0]?.message?.content || "{}";
    const jsonMatch = raw.match(/\{[\s\S]*\}/);
    let parsed: { steps: string[]; target_elements: string[]; timestamps: number[]; target_app: string } = {
      steps: [],
      target_elements: [],
      timestamps: [],
      target_app: "",
    };
    if (jsonMatch) {
      try {
        const obj = JSON.parse(jsonMatch[0]);
        if (Array.isArray(obj.steps) && Array.isArray(obj.target_elements)) {
          const ts = Array.isArray(obj.timestamps) ? obj.timestamps : [];
          const n = Math.min(obj.steps.length, obj.target_elements.length);
          parsed = {
            steps: obj.steps.slice(0, n).map((s: unknown) => String(s).slice(0, 80)),
            target_elements: obj.target_elements.slice(0, n).map((t: unknown) => String(t).slice(0, 40)),
            timestamps: Array.from({ length: n }, (_, i) => {
              const v = Number(ts[i]);
              return Number.isFinite(v) && v >= 0 ? v : -1;
            }),
            target_app: String(obj.target_app || "").trim().slice(0, 40),
          };
        }
      } catch {
        // fall through with empty
      }
    }

    res.status(200).json(parsed);
  } catch (error: unknown) {
    const message = error instanceof Error ? error.message : "Unknown error";
    console.error("Video-steps error:", message);
    res.status(500).json({ error: "Video step extraction failed", detail: message });
  }
}
