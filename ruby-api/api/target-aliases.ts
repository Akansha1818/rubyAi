import type { VercelRequest, VercelResponse } from "@vercel/node";
import { validateRequest } from "../lib/validate";
import { groq } from "../lib/groq";

/**
 * POST /api/target-aliases
 *
 * Given a short target label (e.g. "Table") and an app name (e.g. "Word"),
 * return 3–6 common UI label variants that might appear in that app's
 * accessibility tree. Lets the desktop client expand a single target into
 * multiple candidate exact matches before falling through to fuzzy scoring
 * or vision.
 *
 * Request body:
 *   { target: "Table", app_name: "Word" }
 *
 * Response:
 *   { aliases: ["Table", "Tables", "Insert Table", "Table Split Button", "Add Table"] }
 *
 * Kept cheap (llama-3.1-8b-instant, ~150-250ms). Desktop client caches the
 * result per (app_name, target) so repeat calls are free.
 */
export default async function handler(req: VercelRequest, res: VercelResponse) {
  if (!validateRequest(req, res, ["target", "app_name"])) return;

  const { target, app_name } = req.body as {
    target: string;
    app_name: string;
  };

  const t = String(target || "").slice(0, 60).trim();
  const app = String(app_name || "").slice(0, 40).trim();
  if (!t) {
    return res.status(200).json({ aliases: [] });
  }

  try {
    const completion = await groq.chat.completions.create({
      model: "llama-3.1-8b-instant",
      messages: [
        {
          role: "system",
          content:
            "You list UI accessibility-tree label variants. Return ONLY JSON " +
            "like {\"aliases\":[\"...\",\"...\"]} with 3-6 short strings. " +
            "Include: the exact input, singular/plural, and the app-specific " +
            "literal label. For Office ribbon: include 'Split Button' variant " +
            "when applicable (Table→'Table Split Button', Pictures→'Insert " +
            "Pictures Split Button'). For VS Code: include the Command Palette " +
            "name. Never include sentences — just label text.",
        },
        {
          role: "user",
          content: `App: ${app}\nTarget: ${t}\nReturn JSON with 'aliases' array.`,
        },
      ],
      temperature: 0.1,
      max_tokens: 180,
      response_format: { type: "json_object" },
    });

    const raw = completion.choices[0]?.message?.content || "{}";
    let aliases: string[] = [];
    try {
      const parsed = JSON.parse(raw);
      if (Array.isArray(parsed.aliases)) {
        aliases = parsed.aliases
          .filter((a: unknown) => typeof a === "string")
          .map((a: string) => a.slice(0, 60).trim())
          .filter((a: string) => a.length > 0)
          .slice(0, 6);
      }
    } catch {
      // If JSON parse fails, return empty — client falls back to its
      // static alias table / generic rules.
    }

    // Always include the raw target
    if (!aliases.some((a) => a.toLowerCase() === t.toLowerCase())) {
      aliases.unshift(t);
    }

    return res.status(200).json({ aliases });
  } catch (err: unknown) {
    const msg = err instanceof Error ? err.message : "Unknown error";
    console.error("target-aliases error:", msg);
    // Graceful degradation — never 5xx. Empty array means client uses
    // its built-in fallbacks.
    return res.status(200).json({ aliases: [t], error: msg.slice(0, 120) });
  }
}
