import type { VercelRequest, VercelResponse } from "@vercel/node";
import { groq } from "../lib/groq";
import { validateRequest } from "../lib/validate";

export default async function handler(req: VercelRequest, res: VercelResponse) {
  if (!validateRequest(req, res, ["transcript", "current_name"])) return;

  const { transcript, current_name } = req.body as {
    transcript: string;
    current_name: string;
  };

  const utt = String(transcript || "").trim();
  const name = String(current_name || "").trim();
  if (!utt) {
    return res.status(400).json({ action: "unclear", error: "Empty transcript" });
  }

  try {
    const completion = await groq.chat.completions.create({
      model: "llama-3.1-8b-instant",
      temperature: 0.0,
      max_tokens: 96,
      response_format: { type: "json_object" },
      messages: [
        {
          role: "system",
          content: `You classify a user's reply to a voice-assistant rename prompt.

CONTEXT: Ruby just saved a routine called "${name}" and asked the user:
  "Is '${name}' a good name, or should I rename it?"

The user's reply is given below. Classify into ONE of these actions:

- "keep"    → user is happy with the current name. Examples:
              "yes", "yeah", "good", "that's fine", "the name's good",
              "name is good", "looks good", "perfect", "okay", "leave it",
              "no change", "great", "alright", "i like it", "that works",
              "sounds good", "that's a good name", "it's good"

- "rename"  → user wants to change the name. They may or may not have
              already spoken the new name in the same utterance.
              If they DID say a new name, extract it into "new_name".
              Otherwise omit "new_name" and the caller will prompt them.
              Examples:
                "rename it" → {"action":"rename"}
                "change the name" → {"action":"rename"}
                "no, call it 'morning prep'" → {"action":"rename","new_name":"morning prep"}
                "actually call it design flow" → {"action":"rename","new_name":"design flow"}
                "rename to figma export" → {"action":"rename","new_name":"figma export"}
                "save it as quarterly draft" → {"action":"rename","new_name":"quarterly draft"}

- "cancel"  → user wants to discard the saved routine entirely.
              Examples: "delete it", "throw it away", "don't save it",
              "scrap it", "forget it", "i don't want this routine",
              "remove it"

- "unclear" → reply is off-topic / unrelated / ambiguous / a different
              command. The caller will clear the rename prompt and
              treat the utterance as a brand-new command.
              Examples: "what time is it", "open chrome", "thank you",
              "huh", "uh", "i meant something else"

Return ONLY valid JSON:
{"action":"<one of: keep, rename, cancel, unclear>","new_name":"<optional>"}

Rules for new_name:
- Strip leading "my " and trailing " routine"/"workflow"
- 1-5 words, lowercase, trimmed
- Only include if the user clearly named the new routine inline`,
        },
        { role: "user", content: utt },
      ],
    });

    const raw = completion.choices?.[0]?.message?.content || "{}";
    let parsed: { action: string; new_name?: string } = { action: "unclear" };
    try {
      const obj = JSON.parse(raw);
      const action = String(obj.action || "").toLowerCase().trim();
      if (action === "keep" || action === "cancel" || action === "unclear") {
        parsed = { action };
      } else if (action === "rename") {
        let nm = String(obj.new_name || "").trim().slice(0, 60);
        nm = nm.replace(/^my\s+/i, "")
               .replace(/\s+(routine|workflow)$/i, "")
               .trim();
        if (nm) {
          parsed = { action: "rename", new_name: nm };
        } else {
          parsed = { action: "rename" };
        }
      }
    } catch {

    }

    return res.status(200).json(parsed);
  } catch (error: any) {
    console.error("[classify-rename-response] failed:", error);
    return res.status(500).json({
      action: "unclear",
      error: error?.message || "Classification failed",
    });
  }
}
