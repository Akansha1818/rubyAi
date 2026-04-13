import type { VercelRequest, VercelResponse } from "@vercel/node";
import { groq } from "../lib/groq";
import { validateRequest } from "../lib/validate";

/**
 * POST /api/resolve-conflict
 *
 * Used when Halo has detected a duplicate routine and asked the user to
 * resolve the conflict. The user's response is free-form natural language —
 * we use a fast LLM call to classify intent.
 *
 * Request body:
 *   {
 *     transcript: string,       // what the user said
 *     existing_name: string,    // the name of the existing routine
 *     attempted_name: string,   // what they originally tried to save it as
 *   }
 *
 * Response:
 *   { action: "keep" | "rename" | "cancel" | "unclear", new_name?: string }
 *
 *   - "keep"    → user wants to use the existing routine, drop the new save
 *   - "rename"  → user wants to save under a different name (in new_name)
 *   - "cancel"  → user wants to drop the save entirely
 *   - "unclear" → couldn't tell, caller should re-prompt
 */
export default async function handler(req: VercelRequest, res: VercelResponse) {
  if (!validateRequest(req, res, ["transcript", "existing_name", "attempted_name"])) return;

  const { transcript, existing_name, attempted_name } = req.body as {
    transcript: string;
    existing_name: string;
    attempted_name: string;
  };

  try {
    const completion = await groq.chat.completions.create({
      model: "llama-3.1-8b-instant",
      messages: [
        {
          role: "system",
          content: `You are resolving a routine-save conflict for a voice assistant called Halo.

CONTEXT: The user just tried to save a new routine called "${attempted_name}", but Halo found that an existing routine called "${existing_name}" already has the exact same steps. Halo asked the user "Say 'use existing' to keep it, or say a new name."

The user's response is given below. Classify their intent into ONE of these actions:

- "keep"    → user wants to USE THE EXISTING routine and not save the new one. Phrases: "use existing", "keep it", "use the old one", "yeah keep that", "use that", "yes keep the old", "ok use it", "alright keep what i have", "no save it use the existing", "fine keep it", "the old one is fine"
- "rename"  → user wants to save the new routine under a DIFFERENT NAME. Extract the new name into the "new_name" field. Phrases: "save as my X", "call it X", "name it X", "use the name X", "rename to X", "actually call it X", "let's call it X", "save it as X", "X" (just a bare name like "figma flow")
- "cancel"  → user wants to ABANDON the save entirely. Phrases: "cancel", "never mind", "forget it", "drop it", "scratch that", "abandon", "don't save", "nah forget about it"
- "unclear" → the response is ambiguous, off-topic, or unrelated to the conflict (e.g., "what?", "huh", random other commands)

Return ONLY valid JSON, no markdown, no explanation:

For keep: {"action": "keep"}
For cancel: {"action": "cancel"}
For rename: {"action": "rename", "new_name": "extracted name here"}
For unclear: {"action": "unclear"}

CRITICAL RULES for "rename":
- new_name should be SHORT (1-5 words), NO trailing "routine" or "workflow", NO leading "my"
- Examples:
  - "save as my figma export flow" → {"action": "rename", "new_name": "figma export flow"}
  - "call it tutorial v2" → {"action": "rename", "new_name": "tutorial v2"}
  - "actually scrap that name and use export master" → {"action": "rename", "new_name": "export master"}
  - just "morning prep" → {"action": "rename", "new_name": "morning prep"}

CRITICAL RULES for "keep":
- "yeah keep what i had" → {"action": "keep"}
- "the existing one is fine" → {"action": "keep"}
- "use the old one bro" → {"action": "keep"}

CRITICAL RULES for "cancel":
- "never mind, forget it" → {"action": "cancel"}
- "scrap the whole thing" → {"action": "cancel"}`,
        },
        {
          role: "user",
          content: transcript,
        },
      ],
      temperature: 0.1,
      max_tokens: 128,
    });

    const raw = completion.choices[0]?.message?.content || "{}";
    const jsonMatch = raw.match(/\{[\s\S]*\}/);
    let parsed: { action: string; new_name?: string } = { action: "unclear" };
    if (jsonMatch) {
      try {
        const obj = JSON.parse(jsonMatch[0]);
        const action = String(obj.action || "").toLowerCase();
        if (action === "keep" || action === "cancel" || action === "unclear") {
          parsed = { action };
        } else if (action === "rename") {
          let name = String(obj.new_name || "").trim().slice(0, 60);
          // Strip trailing routine/workflow + leading "my "
          name = name.replace(/^my\s+/i, "").replace(/\s+(routine|workflow)$/i, "").trim();
          if (name) {
            parsed = { action: "rename", new_name: name };
          } else {
            parsed = { action: "unclear" };
          }
        }
      } catch {
        // fall through with unclear
      }
    }

    res.status(200).json(parsed);
  } catch (error: unknown) {
    const message = error instanceof Error ? error.message : "Unknown error";
    console.error("resolve-conflict error:", message);
    res.status(500).json({ action: "unclear", error: message });
  }
}
