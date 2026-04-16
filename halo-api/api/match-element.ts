import type { VercelRequest, VercelResponse } from "@vercel/node";
import { groq } from "../lib/groq";
import { validateRequest } from "../lib/validate";

/**
 * POST /api/match-element
 *
 * Called by Halo's strict element matcher (used for video-learned routine
 * replay) when the local fast-path fails to find a confident match. The
 * LLM picks the best candidate by INDEX from a short list — returning an
 * index rather than free-form text prevents hallucination.
 *
 * Request body:
 *   {
 *     target: string,              // what the user/narrator said (e.g. "Options")
 *     candidates: string[],        // list of visible UI element labels (max 30)
 *     app_name: string,            // e.g. "Word" — helps the LLM disambiguate
 *     context?: string,            // optional: step text, current URL, etc.
 *   }
 *
 * Response:
 *   { index: number | -1, reason: string }
 *
 * index = -1 means "none of these are a good match — caller should give up"
 */
export default async function handler(req: VercelRequest, res: VercelResponse) {
  if (!validateRequest(req, res, ["target", "candidates", "app_name"])) return;

  const { target, candidates, app_name, context } = req.body as {
    target: string;
    candidates: string[];
    app_name: string;
    context?: string;
  };

  if (!Array.isArray(candidates) || candidates.length === 0) {
    return res.status(200).json({ index: -1, reason: "no candidates provided" });
  }

  // Cap candidates at 30 to keep the prompt small + fast
  const caps = candidates.slice(0, 30).map((c) => String(c).slice(0, 120));
  const numbered = caps.map((c, i) => `${i}: ${c}`).join("\n");

  const extra = context ? `\nAdditional context: ${context.slice(0, 200)}` : "";

  try {
    const completion = await groq.chat.completions.create({
      model: "llama-3.1-8b-instant",
      messages: [
        {
          role: "system",
          content: `You match a target UI element label to the best candidate from a list of visible elements in "${app_name}".

RULES:
1. Return ONLY valid JSON, no markdown, no explanation: {"index": <number>, "reason": "<short>"}
2. index is the 0-based index of the best candidate, or -1 if none are a good match.
3. The target is what a user/narrator said — it may be imprecise.
4. Prefer the candidate whose MEANING matches the target, not just shared characters.
5. CRITICAL: "Options" is NOT the same as "More Options" or "New Options" or "Font Options" — these are different buttons. Only match "Options" to a candidate that is literally "Options" or contains "Options" as the whole semantic match.
6. "File" should match "File", "File Tab", "File Menu" — but NOT "Open File" or "New File".
7. "Save" should match "Save", "Save button" — but NOT "Save As" which is a different action.
8. "Language" should match "Language" or "Language settings" or "Language English (United States)" — because the bare target matches the label's PURPOSE even if the label is longer.
9. If multiple candidates are equally good, pick the SHORTEST label — more specific wins.
10. If NONE of the candidates mean the same thing as the target, return {"index": -1, "reason": "no semantic match"}. Do not guess.

EXAMPLES:
target: "Options"
candidates:
  0: More Options
  1: File
  2: Options
  3: Font Options
→ {"index": 2, "reason": "exact match"}

target: "Options"
candidates:
  0: More Options
  1: Home
  2: View
→ {"index": -1, "reason": "More Options is a different button, no plain Options here"}

target: "Save"
candidates:
  0: Save As
  1: Save
  2: Save button
→ {"index": 1, "reason": "exact match; Save As is a different action"}

target: "Language"
candidates:
  0: English (United States)
  1: Language settings
  2: Language English (United States)
→ {"index": 1, "reason": "shortest label that semantically matches"}

target: "Export"
candidates:
  0: Import
  1: File
  2: Home
→ {"index": -1, "reason": "no candidate means Export"}`,
        },
        {
          role: "user",
          content: `Target: ${String(target).slice(0, 120)}${extra}\n\nCandidates:\n${numbered}`,
        },
      ],
      temperature: 0.0,
      max_tokens: 100,
    });

    const raw = completion.choices[0]?.message?.content || "{}";
    const jsonMatch = raw.match(/\{[\s\S]*\}/);
    let parsed: { index: number; reason: string } = { index: -1, reason: "parse failed" };
    if (jsonMatch) {
      try {
        const obj = JSON.parse(jsonMatch[0]);
        const idx = Number(obj.index);
        if (Number.isInteger(idx) && idx >= -1 && idx < caps.length) {
          parsed = {
            index: idx,
            reason: String(obj.reason || "").slice(0, 200),
          };
        }
      } catch {
        // fall through
      }
    }

    res.status(200).json(parsed);
  } catch (error: unknown) {
    const message = error instanceof Error ? error.message : "Unknown error";
    console.error("match-element error:", message);
    // Return -1 on error — caller falls back to its own logic
    res.status(200).json({ index: -1, reason: message.slice(0, 200), error: message });
  }
}
