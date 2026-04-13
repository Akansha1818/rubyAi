import type { VercelRequest, VercelResponse } from "@vercel/node";
import { groq } from "../lib/groq";
import { validateRequest } from "../lib/validate";

/**
 * POST /api/classify-stop
 *
 * Called when Halo is in an "exclusive" mode (e.g., video learning in progress)
 * and needs to know whether an utterance is a stop/cancel command. Everything
 * non-stop is silently ignored during these modes to protect long-running
 * async work from noise hallucinations and accidental commands.
 *
 * Request body:
 *   {
 *     transcript: string,
 *     context: string,  // e.g. "video_learning", "transcribing"
 *   }
 *
 * Response:
 *   { action: "stop" | "ignore" }
 */
export default async function handler(req: VercelRequest, res: VercelResponse) {
  if (!validateRequest(req, res, ["transcript", "context"])) return;

  const { transcript, context } = req.body as {
    transcript: string;
    context: string;
  };

  try {
    const completion = await groq.chat.completions.create({
      model: "llama-3.1-8b-instant",
      messages: [
        {
          role: "system",
          content: `You are a strict classifier. Halo is currently running a long background task: ${context}. The user just said something. You MUST decide whether they want to STOP the current task, or whether it's unrelated noise/chatter that should be IGNORED.

Return ONLY valid JSON, no markdown, no explanation: {"action": "stop"} or {"action": "ignore"}.

STOP signals — ANY phrase indicating the user wants to abort, cancel, quit, or kill the current task:
- Direct: "stop", "cancel", "quit", "abort", "halt", "kill it", "end it", "stop this"
- Polite: "please stop", "stop please", "can you stop", "cancel this please"
- Indirect: "never mind", "forget it", "forget that", "forget the whole thing", "drop it", "scratch that", "don't bother", "nah forget it", "actually nevermind"
- Frustrated: "stop stop stop", "enough", "that's enough", "i changed my mind", "not this"
- Urgent: "stop now", "stop right now", "stop immediately", "wait stop", "hold on stop"
- Shutdown-adjacent: "shutdown", "goodbye", "i'm done", "that's all", "close it", "quit halo"

IGNORE everything else — ANY of:
- Random conversation, mumbling, chatter, "uh", "hmm", "ouch", "what", "okay"
- New task requests (the user is saying them mid-task by accident)
- Affirmations ("yes", "sure", "good")
- Pondering ("let me think", "hmm interesting")
- Questions about progress ("how long", "is it done")
- Literally anything that isn't a direct stop request
- Single-word exclamations: "wow", "ouch", "hmm", "beep", "oh"

When in doubt, pick "ignore". Only pick "stop" when the user VERY CLEARLY wants to cancel.

EXAMPLES:
- "stop this" → {"action": "stop"}
- "please cancel" → {"action": "stop"}
- "actually never mind forget the whole thing" → {"action": "stop"}
- "ok nevermind" → {"action": "stop"}
- "wait stop stop" → {"action": "stop"}
- "ouch ouch" → {"action": "ignore"}
- "beep beep" → {"action": "ignore"}
- "how's it going" → {"action": "ignore"}
- "yeah okay cool" → {"action": "ignore"}
- "hmm interesting" → {"action": "ignore"}
- "wow that's long" → {"action": "ignore"}
- "can you also insert a table" → {"action": "ignore"}  (new task, not a stop)
- "are you done yet" → {"action": "ignore"}`,
        },
        {
          role: "user",
          content: transcript,
        },
      ],
      temperature: 0.0,
      max_tokens: 32,
    });

    const raw = completion.choices[0]?.message?.content || "{}";
    const jsonMatch = raw.match(/\{[\s\S]*\}/);
    let parsed: { action: "stop" | "ignore" } = { action: "ignore" };
    if (jsonMatch) {
      try {
        const obj = JSON.parse(jsonMatch[0]);
        const action = String(obj.action || "").toLowerCase();
        if (action === "stop") {
          parsed = { action: "stop" };
        }
      } catch {
        // default to ignore
      }
    }

    res.status(200).json(parsed);
  } catch (error: unknown) {
    const message = error instanceof Error ? error.message : "Unknown error";
    console.error("classify-stop error:", message);
    // When unsure, default to IGNORE — never cancel on an LLM failure.
    res.status(200).json({ action: "ignore", error: message });
  }
}
