import type { VercelRequest, VercelResponse } from "@vercel/node";
import { groq } from "../lib/groq";
import { validateRequest } from "../lib/validate";

const MODEL = "meta-llama/llama-4-scout-17b-16e-instruct";
const MAX_TOKENS = 600;

export default async function handler(req: VercelRequest, res: VercelResponse) {
  if (!validateRequest(req, res, ["image_base64"])) return;

  const {
    image_base64,
    intent,
    intent_arg,
    app_name,
  } = req.body as {
    image_base64: string;
    intent?: string;
    intent_arg?: string;
    app_name?: string;
  };

  const b64 = String(image_base64 || "").trim();
  if (!b64) return res.status(400).json({ error: "Empty image" });
  if (b64.length > 8 * 1024 * 1024) {
    return res.status(413).json({ error: "Image too large (max 8MB base64)" });
  }

  const sys = buildSystemPrompt(intent || "describe", intent_arg || "", app_name || "");

  try {
    const completion = await groq.chat.completions.create({
      model: MODEL,
      temperature: 0.3,
      max_tokens: MAX_TOKENS,
      messages: [
        { role: "system", content: sys },
        {
          role: "user",
          content: [
            {
              type: "image_url",
              image_url: { url: `data:image/png;base64,${b64}` },
            },
            { type: "text", text: "Here is the user's selection. Respond per the instructions above." },
          ] as any,
        },
      ],
    });

    const reply = (completion.choices?.[0]?.message?.content || "").trim() ||
      "I couldn't describe that.";

    return res.json({
      reply,
      spoken: shortenForTts(reply),
    });
  } catch (err: any) {
    console.error("[describe-image] failed:", err);
    return res.status(500).json({ error: err?.message || "Describe failed" });
  }
}

function buildSystemPrompt(intent: string, arg: string, appName: string): string {
  const ctx = appName
    ? `\nContext: the user is currently in "${appName}".`
    : "";

  const i = (intent || "describe").toLowerCase().trim();

  if (i === "describe" || i === "what") {
    return (
      "Describe what's in the user's selection in one or two short sentences. " +
      "Be concrete and literal — what you actually see, not what it might mean. " +
      "If the selection shows a diagram, UI screenshot, or designed artifact, name " +
      "the main elements (e.g. 'a button labeled Save', 'a pie chart with three slices'). " +
      "No preamble." + ctx
    );
  }

  if (i === "explain") {
    return (
      "Explain what's in the user's selection in plain English. If it's code, " +
      "say what it does and flag anything subtle. If it's a diagram or chart, " +
      "describe what it conveys. Keep it under 3 short paragraphs. No preamble." + ctx
    );
  }

  if (i === "summarize") {
    return (
      "Summarize what's visible in the user's selection in 3 to 5 short bullet " +
      "points capturing the key ideas. Each bullet on its own line, prefixed " +
      "with '- '. No preamble." + ctx
    );
  }

  if (i === "translate") {
    const lang = (arg || "English").trim();
    return (
      `Read any text visible in the user's selection and translate it to ${lang}. ` +
      "Preserve line breaks. Output ONLY the translation — no preamble, no labels." + ctx
    );
  }

  if (i === "rewrite") {
    const style = (arg || "clearer and more concise").trim();
    return (
      `Read any text visible in the user's selection and rewrite it to be ${style}. ` +
      "Output ONLY the rewritten text — no preamble." + ctx
    );
  }

  if (i === "custom") {
    const instr = (arg || "describe it").trim();
    return (
      `Apply this instruction to the user's selection: ${instr}\n\n` +
      "Output ONLY the result — no preamble, no explanation of what you did." + ctx
    );
  }

  return (
    "Describe the user's selection in one or two short sentences. No preamble." + ctx
  );
}

function shortenForTts(reply: string): string {
  const plain = reply.trim()
    .split("\n")
    .map((l) => l.replace(/^[-*]\s+/, "").trim())
    .filter(Boolean)
    .join(". ");
  if (plain.length <= 320) return plain;
  return plain.slice(0, 310).replace(/\s+\S*$/, "") + "…";
}
