import type { VercelRequest, VercelResponse } from "@vercel/node";
import { groq } from "../lib/groq";
import { validateRequest } from "../lib/validate";

const MODEL = "llama-3.3-70b-versatile";
const MAX_INPUT_CHARS = 16_000;
const MAX_OUTPUT_TOKENS = 800;

export default async function handler(req: VercelRequest, res: VercelResponse) {
  if (!validateRequest(req, res, ["text", "action"])) return;

  const {
    text,
    action,
    language,
    style,
    instruction,
  } = req.body as {
    text: string;
    action: string;
    language?: string;
    style?: string;
    instruction?: string;
  };

  const clean = String(text || "").trim();
  if (!clean) {
    return res.status(400).json({ error: "Empty clipboard" });
  }
  if (clean.length > MAX_INPUT_CHARS) {
    return res.status(413).json({
      error: `Clipboard content is too long (${clean.length} chars, max ${MAX_INPUT_CHARS}).`,
    });
  }

  const actionLower = String(action || "").trim().toLowerCase();
  const systemPrompt = buildSystemPrompt(actionLower, { language, style, instruction });
  if (!systemPrompt) {
    return res.status(400).json({
      error: `Unknown action "${action}". Expected one of: summarize, explain, translate, rewrite, custom.`,
    });
  }

  try {
    const completion = await groq.chat.completions.create({
      model: MODEL,
      temperature: 0.3,
      max_tokens: MAX_OUTPUT_TOKENS,
      messages: [
        { role: "system", content: systemPrompt },
        { role: "user", content: clean },
      ],
    });

    const reply =
      (completion.choices?.[0]?.message?.content || "").trim() ||
      "I couldn't produce a result for that.";

    return res.json({
      reply,
      spoken: shortenForTts(reply),
    });
  } catch (err: any) {
    console.error("[clipboard-action] failed:", err);
    return res.status(500).json({
      error: err?.message || "Clipboard action failed",
    });
  }
}

function buildSystemPrompt(
  action: string,
  opts: { language?: string; style?: string; instruction?: string },
): string | null {
  switch (action) {
    case "summarize":
      return (
        "Summarize the user's clipboard text. Respond with 3 to 5 short bullet " +
        "points capturing the key ideas. No preamble, no 'here is a summary'. " +
        "Just the bullets, each on its own line, prefixed with '- '."
      );

    case "explain":
      return (
        "Explain the user's clipboard text in plain English as if the reader is " +
        "smart but unfamiliar with the topic. Keep it under 4 short paragraphs. " +
        "If the text is code, describe what it does and point out anything subtle. " +
        "If it's an error message, explain the likely cause and a suggested fix. " +
        "No preamble."
      );

    case "translate": {
      const lang = (opts.language || "English").trim();
      return (
        `Translate the user's clipboard text into ${lang}. Preserve tone, ` +
        "formatting, and line breaks. Output ONLY the translation — no " +
        "preamble, no 'here is the translation'."
      );
    }

    case "rewrite": {
      const style = (opts.style || "clearer and more concise").trim();
      return (
        `Rewrite the user's clipboard text to be ${style}. Keep the same ` +
        "meaning. Preserve formatting and structure. Output ONLY the " +
        "rewritten text — no preamble."
      );
    }

    case "custom": {
      const instr = (opts.instruction || "").trim();
      if (!instr) return null;
      return (
        `Apply the following instruction to the user's clipboard text: ${instr}\n\n` +
        "Output ONLY the result — no preamble, no explanation of what you did."
      );
    }

    default:
      return null;
  }
}

function shortenForTts(reply: string): string {
  const trimmed = reply.trim();

  const plain = trimmed
    .split("\n")
    .map((line) => line.replace(/^[-*]\s+/, "").trim())
    .filter(Boolean)
    .join(". ");

  if (plain.length <= 350) return plain;
  return plain.slice(0, 340).replace(/\s+\S*$/, "") + "…";
}
