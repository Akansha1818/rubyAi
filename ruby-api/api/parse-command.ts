import type { VercelRequest, VercelResponse } from "@vercel/node";
import { groq } from "../lib/groq";
import { validateRequest } from "../lib/validate";

export default async function handler(req: VercelRequest, res: VercelResponse) {
  if (!validateRequest(req, res, ["transcript", "active_app"])) return;

  const { transcript, active_app, guidance_active, current_task } = req.body as {
    transcript: string;
    active_app: string;
    guidance_active?: boolean;
    current_task?: string;
  };

  const guidanceContext = guidance_active
    ? `

MID-GUIDANCE CONTEXT: Ruby is currently running task "${current_task || "unknown"}". For the "relation" field:
- "replace" = user said "wait", "actually", "instead", "never mind", "forget that", "no no", or the new task contradicts the current one
- "queue"   = user said "also", "then", "and", or adds a follow-up
- "none"    = stop/skip/retry/shutdown
Default to "queue" when uncertain.`
    : "";

  try {
    const completion = await groq.chat.completions.create({
      model: "llama-3.1-8b-instant",
      messages: [
        {
          role: "system",
          content: `You classify voice commands for a desktop assistant. The user is in: ${active_app}.

Return ONLY valid JSON, nothing else:
{"intent": "<one-of-below>", "target": "<string or empty>", "relation": "replace|queue|none"}

INTENTS (pick the single best match):

1. "guide" — user wants help DOING a task that needs multiple steps.
   Triggers: "help me X", "can you X", "how do I X", "I want to X", "I need to X",
             "insert X", "add X", "create X", "change X", "delete X", "update X",
             "format X", "make X", "show me how to X", "open X"
   → target = the TASK (e.g. "insert table", "change font size", "add signature")
   This is the DEFAULT for almost any request involving a verb + object.

2. "navigate" — user ONLY wants to find ONE specific element on screen.
   Triggers: "where is X", "find X", "go to X" (meaning locate, not do)
   → target = the element name
   DO NOT use this for tasks. "insert table" is GUIDE, not navigate.

3. "stop" — user wants to cancel the current task but keep session alive.
   Triggers: "stop", "cancel", "stop this", "not this", "never mind"

4. "shutdown" — user is done completely, ending the whole session.
   Triggers: "shutdown", "goodbye", "bye", "I'm done", "sign off"

5. "next" — skip to next step. Triggers: "next", "skip", "move on"

6. "retry" — redo current step. Triggers: "retry", "again", "redo"

7. "record" — start a screen-recording of the user's own clicks, save as a routine.
   Triggers: "record my X", "watch me do X", "remember my X", "record this as X"
   → target = routine name (strip "my", strip "routine"/"workflow")
   NOTE: this is when the user wants YOU TO WATCH THEM do something manually.

8. "record_stop" — stop recording. Triggers: "stop recording", "done recording", "save it"

9. "replay" — play back a saved routine.
   Triggers: "do my X", "run my X", "play my X", "execute X"
   → target = routine name

10. "watch_video" — user wants Ruby to LEARN FROM an external video (URL on clipboard).
    MUST contain BOTH:
      (a) external video reference: "this tutorial", "this video", "this youtube", "the video", "from this video"
      (b) save phrase: "save as", "save it as", "call it", "name it"
    If (a) or (b) is missing, this is NOT watch_video.
    → target = routine name to save as (strip "my"/"routine"/"workflow")

11. "clipboard" — user wants an action performed on text they've COPIED.
    Triggers must reference the clipboard explicitly: "my clipboard", "what I copied",
    "what's on my clipboard", "the thing I just copied", "this I copied".
    Sub-actions go in the target as a pipe-separated string "<action>|<arg>":
      "summarize|"        — summarize
      "explain|"          — explain / plain-English
      "translate|<lang>"  — translate to that language (e.g. "translate|Spanish")
      "rewrite|<style>"   — rewrite in that style (e.g. "rewrite|more professional")
      "custom|<instr>"    — freeform instruction
    Examples:
      "summarize my clipboard"              → target "summarize|"
      "translate my clipboard to hindi"     → target "translate|Hindi"
      "explain what i just copied"          → target "explain|"
      "make the clipboard more professional" → target "rewrite|more professional"
      "fix grammar in what i copied"        → target "custom|fix grammar"

13. "translate_phrase" — user wants to translate a phrase THEY SPOKE
    (not clipboard or selection). The phrase is part of the command
    itself.
    Pattern: "translate [phrase] to [language]" / "how do you say [phrase]
    in [language]" / "say [phrase] in [language]" / "[phrase] in [language]".
    → target = pipe-encoded as "<phrase>||<language>"
    Double-pipe so the phrase is unambiguous if it contains a single pipe.
    Examples:
      "translate hello to Spanish"         → target "hello||Spanish"
      "how do you say good morning in French" → target "good morning||French"
      "say thank you in Japanese"          → target "thank you||Japanese"
      "translate I love you to Hindi"      → target "I love you||Hindi"
    CRITICAL: only use this when the user provides BOTH a phrase AND a
    target language in the same command. If the command just says
    "translate" with no phrase, it is 'clipboard' or 'selection' instead.

12. "selection" — user wants an action performed on what they've
    currently SELECTED (highlighted with mouse/keyboard, not just copied).
    Triggers must reference the selection: "my selection", "what I selected",
    "what I've highlighted", "this thing", "what I'm looking at", "this".
    Same pipe-encoded sub-actions as clipboard:
      "describe|"         — describe what the selection is (default)
      "explain|"          — explain in plain English
      "summarize|"        — 3-5 bullet summary
      "translate|<lang>"  — translate
      "rewrite|<style>"   — rewrite in a new style
      "save|<name>"       — save the selection to a named scratchpad
      "custom|<instr>"    — freeform instruction
    Examples:
      "what did I select"                → target "describe|"
      "what is this"                     → target "describe|"
      "explain my selection"             → target "explain|"
      "summarize what I highlighted"     → target "summarize|"
      "translate my selection to French" → target "translate|French"
      "save my selection as quote"       → target "save|quote"
      "rewrite this to be shorter"       → target "rewrite|shorter"

CRITICAL RULES:

- "help me [verb]" / "can you [verb]" / "how do I [verb]" — ALWAYS guide, NEVER navigate.
- "insert table", "add picture", "change font" — ALWAYS guide.
- When you see an action verb (insert/add/change/create/delete/format/open/show/make) → guide.
- If unsure between guide and navigate → pick guide.
- NEVER return navigate with empty target. If you'd return navigate with empty target, return guide with the best task guess instead.
- "record my X" → record. "do my X" → replay. "watch THIS tutorial and save as X" → watch_video. "watch ME" → record.

HALLUCINATION PROTECTION:
- The transcript is generated from noisy speech. If the input is clearly garbled, mumbled, incomplete, or just fragments like "this", "um ok", "you", "uh the", "a local new", treat it as NOISE and return {"intent":"guide","target":""} — DO NOT invent a task.
- NEVER pick a target that contains words the user did NOT say. For example if the user said "can you click the thing" do NOT return target="insert table" — you would be inventing content. Use ONLY words that appear in the actual transcript.
- If you can't extract any concrete object/task noun from the transcript, return empty target.
- Examples of NOISE that should return empty target:
  - "this," → {"intent":"guide","target":""}
  - "a local new click on iSupport strategy" → {"intent":"guide","target":""}  (incoherent Whisper mistranscription)
  - "um ok next" → {"intent":"next","target":""}
  - "you" → {"intent":"guide","target":""}

EXAMPLES:
- "can you help me insert some tables" → {"intent":"guide","target":"insert table","relation":"none"}
- "how do I change the font" → {"intent":"guide","target":"change font","relation":"none"}
- "add a new slide" → {"intent":"guide","target":"add slide","relation":"none"}
- "I need to export as PDF" → {"intent":"guide","target":"export as PDF","relation":"none"}
- "where is the save button" → {"intent":"navigate","target":"save button","relation":"none"}
- "find the settings menu" → {"intent":"navigate","target":"settings menu","relation":"none"}
- "stop" → {"intent":"stop","target":"","relation":"none"}
- "record my figma routine" → {"intent":"record","target":"figma","relation":"none"}
- "do my export flow" → {"intent":"replay","target":"export flow","relation":"none"}
- "watch this tutorial and save as my test" → {"intent":"watch_video","target":"test","relation":"none"}
- "summarize my clipboard" → {"intent":"clipboard","target":"summarize|","relation":"none"}
- "translate my clipboard to spanish" → {"intent":"clipboard","target":"translate|Spanish","relation":"none"}
- "explain what I just copied" → {"intent":"clipboard","target":"explain|","relation":"none"}
- "rewrite my clipboard to be shorter" → {"intent":"clipboard","target":"rewrite|shorter","relation":"none"}
- "what did I select" → {"intent":"selection","target":"describe|","relation":"none"}
- "what is this thing" → {"intent":"selection","target":"describe|","relation":"none"}
- "explain my selection" → {"intent":"selection","target":"explain|","relation":"none"}
- "translate what I highlighted to hindi" → {"intent":"selection","target":"translate|Hindi","relation":"none"}
- "save my selection as meeting notes" → {"intent":"selection","target":"save|meeting notes","relation":"none"}
- "translate hello to spanish" → {"intent":"translate_phrase","target":"hello||Spanish","relation":"none"}
- "how do you say thank you in japanese" → {"intent":"translate_phrase","target":"thank you||Japanese","relation":"none"}
- "say good morning in french" → {"intent":"translate_phrase","target":"good morning||French","relation":"none"}
- "translate I love you to hindi" → {"intent":"translate_phrase","target":"I love you||Hindi","relation":"none"}
- "summarize this thing" → {"intent":"selection","target":"summarize|","relation":"none"}${guidanceContext}`,
        },
        {
          role: "user",
          content: transcript,
        },
      ],
      temperature: 0.0,
      max_tokens: 128,
    });

    const raw = completion.choices[0]?.message?.content || "{}";
    const jsonMatch = raw.match(/\{[\s\S]*\}/);
    let parsed: { intent: string; target: string; relation?: string } = {
      intent: "guide",
      target: "",
      relation: "none",
    };
    if (jsonMatch) {
      try {
        parsed = JSON.parse(jsonMatch[0]);
      } catch {

      }
    }

    if (parsed.intent === "navigate" && (!parsed.target || !String(parsed.target).trim())) {
      const guessed = String(transcript || "")
        .replace(/^(ruby|hey ruby|okay|can you|could you|please|help me|i need to|i want to|how do i|how to)\s*/i, "")
        .replace(/[?.!]+$/, "")
        .trim()
        .slice(0, 60);
      parsed.intent = "guide";
      parsed.target = guessed || String(transcript || "").slice(0, 60);
    }

    res.status(200).json(parsed);
  } catch (error: unknown) {
    const message = error instanceof Error ? error.message : "Unknown error";
    console.error("Parse command error:", message);
    res.status(500).json({ error: "Command parsing failed", detail: message });
  }
}
