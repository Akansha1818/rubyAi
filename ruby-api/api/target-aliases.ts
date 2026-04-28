import type { VercelRequest, VercelResponse } from "@vercel/node";
import { validateRequest } from "../lib/validate";
import { groq } from "../lib/groq";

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

    }

    if (!aliases.some((a) => a.toLowerCase() === t.toLowerCase())) {
      aliases.unshift(t);
    }

    return res.status(200).json({ aliases });
  } catch (err: unknown) {
    const msg = err instanceof Error ? err.message : "Unknown error";
    console.error("target-aliases error:", msg);

    return res.status(200).json({ aliases: [t], error: msg.slice(0, 120) });
  }
}
