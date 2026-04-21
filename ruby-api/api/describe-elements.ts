import type { VercelRequest, VercelResponse } from "@vercel/node";
import { validateRequest } from "../lib/validate";
import { groq } from "../lib/groq";

/**
 * POST /api/describe-elements
 *
 * Given a screenshot of a browser page + a list of step instructions,
 * return a rich visual description for EACH step so the desktop client
 * can re-match to the live DOM by description (avoids coord-drift that
 * comes from using the vision LLM's raw coordinates directly).
 *
 * Key speed trick: ONE vision call returns descriptions for ALL N steps.
 *
 * Request body:
 *   {
 *     screenshot_base64: string,   // PNG base64 of current browser viewport
 *     steps: string[],             // e.g. ["Click Compose", "Type recipient email in To field"]
 *     app_name?: string,           // e.g. "Gmail", "ChatGPT"
 *   }
 *
 * Response:
 *   { descriptions: string[] }     // one per input step, same length
 *
 * A description is a short visual phrase that uniquely identifies the
 * target element by color/position/neighbors. The desktop client then
 * fuzzy-matches this description against its DOM-scanned element labels.
 * Example: "the blue Compose button in the top-left sidebar, above Inbox"
 */
export default async function handler(req: VercelRequest, res: VercelResponse) {
  if (!validateRequest(req, res, ["screenshot_base64", "steps"])) return;

  const { screenshot_base64, steps, app_name } = req.body as {
    screenshot_base64: string;
    steps: string[];
    app_name?: string;
  };

  if (!Array.isArray(steps) || steps.length === 0) {
    return res.status(400).json({ error: "steps must be a non-empty array" });
  }
  if (steps.length > 8) {
    return res.status(400).json({ error: "max 8 steps per call" });
  }

  const safeApp = (app_name || "web app").slice(0, 40);

  const prompt = buildBatchPrompt(steps, safeApp);

  try {
    const completion = await groq.chat.completions.create({
      model: "meta-llama/llama-4-scout-17b-16e-instruct",
      messages: [
        {
          role: "user",
          content: [
            { type: "text", text: prompt },
            {
              type: "image_url",
              image_url: { url: `data:image/png;base64,${screenshot_base64}` },
            },
          ],
        },
      ],
      temperature: 0.1,
      max_tokens: 700,
      response_format: { type: "json_object" },
    });

    const raw = completion.choices[0]?.message?.content || "{}";
    const descriptions = parseDescriptions(raw, steps.length);
    return res.status(200).json({ descriptions });
  } catch (err: unknown) {
    const msg = err instanceof Error ? err.message : "Unknown error";
    console.error("describe-elements error:", msg);
    // Graceful degradation — return empty strings so caller falls back
    // to plain DOM matching. Never 5xx here; a vision failure must not
    // break guidance.
    return res.status(200).json({
      descriptions: steps.map(() => ""),
      error: msg.slice(0, 200),
    });
  }
}

function buildBatchPrompt(steps: string[], app_name: string): string {
  const numbered = steps.map((s, i) => `${i + 1}. ${s}`).join("\n");
  return `You see a screenshot of the "${app_name}" web page.

For each numbered step below, identify the ONE element in the screenshot that best matches what the user needs to click, type into, or interact with for that step.

Steps:
${numbered}

For each step, write a SHORT visual description (under 80 characters) that uniquely identifies the element. Include:
- The element's exact visible text (its label)
- Its visual position (top-left, header, sidebar, bottom-right, etc.)
- One distinguishing visual cue (color, icon, neighbor) if the label appears multiple times

Rules:
- Use the EXACT visible label text when present. Don't paraphrase.
- If multiple elements share the same label, disambiguate by position or nearby elements.
- If you cannot find the element in the screenshot, return an empty string for that step.
- Return JSON only, no prose.

Response format:
{"descriptions": ["<desc for step 1>", "<desc for step 2>", ...]}

Your descriptions array MUST have exactly ${steps.length} entries in the same order as the steps.`;
}

function parseDescriptions(raw: string, n: number): string[] {
  try {
    const cleaned = raw.replace(/^```json\s*/i, "").replace(/^```\s*/i, "").replace(/```$/i, "").trim();
    const parsed = JSON.parse(cleaned);
    const arr = parsed.descriptions;
    if (Array.isArray(arr)) {
      const out: string[] = [];
      for (let i = 0; i < n; i++) {
        const v = arr[i];
        out.push(typeof v === "string" ? v.slice(0, 200) : "");
      }
      return out;
    }
  } catch {
    // fall through
  }
  return Array(n).fill("");
}
