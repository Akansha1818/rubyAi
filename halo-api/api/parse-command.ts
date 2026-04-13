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
    ? `\n\nCRITICAL CONTEXT: Halo is CURRENTLY running a guided task: "${current_task || "unknown"}". The user just spoke while that task is in progress. You MUST decide how this new utterance relates to the active task by choosing the "relation" field.

DEFAULT to "queue" when in doubt. Only use "replace" when the user CLEARLY wants to abandon the current task.

REPLACE signals (STRONG — always "replace"):
- ANY of these words/phrases: "wait", "actually", "instead", "instead of", "I meant", "never mind", "forget that", "cancel that", "no no", "stop doing", "don't", "not this", "rather", "change of plans"
- The new task CONTRADICTS or SUBSTITUTES the current one (e.g., current: "add table", new: "insert picture" — these are alternatives, not additions)
- The new utterance REFERENCES the current task to negate it (e.g., "instead of X, do Y", "don't add the table, add a picture")
- The user seems confused or corrected themselves

QUEUE signals (only when CLEARLY additive):
- Starts with "also", "then", "after that", "and then", "plus", "next"
- The new task is a natural CONTINUATION that adds to the current one without negating it (e.g., current: "insert picture", new: "also add a caption below it")

NONE = the utterance is stop/skip/retry/shutdown — not a new task at all.

CRITICAL EXAMPLES:
- current="add table", user says "wait instead of adding table tell me how to insert pictures" → relation="replace" (has "wait", "instead of", and contradicts)
- current="add table", user says "actually insert a picture" → relation="replace" (has "actually")
- current="add table", user says "no do pictures instead" → relation="replace"
- current="add table", user says "then also add a header row" → relation="queue" (has "then also", extends naturally)
- current="add table", user says "insert picture" (no context words) → relation="queue" (no correction words, no "instead" — assume they want both)

Return BOTH intent AND relation when guidance is active.`
    : "";

  try {
    const completion = await groq.chat.completions.create({
      model: "llama-3.1-8b-instant",  // Fastest model for simple intent parsing
      messages: [
        {
          role: "system",
          content: `Parse voice commands for a desktop cursor guide assistant. The user is currently in: ${active_app}. Return ONLY valid JSON, no other text: {"intent": "navigate"|"guide"|"stop"|"shutdown"|"next"|"retry"|"record"|"record_stop"|"replay"|"watch_video", "target": "string", "relation": "replace"|"queue"|"none"}.${guidanceContext}

Rules for choosing intent:
- "guide" = ANY task that needs steps. Examples: "insert picture", "change font", "add table", "how do I...", "can you help me...", "I want to..."
- "navigate" = ONLY when user wants to find ONE specific button/element. Examples: "where is save button", "go to File menu", "find settings"
- "stop" = user wants to stop/cancel the CURRENT task but keep talking. They might have more requests.
- "shutdown" = user is DONE completely and wants to end the entire conversation. They're saying farewell, goodbye, signing off, done for the day, don't need help anymore.
- "next" = user wants to skip to next step
- "retry" = user wants to redo current step
- "record" = user wants Halo to WATCH and remember a workflow. Target = the routine name. Examples: "record my figma routine", "watch me do my morning routine", "remember this as my export flow", "learn my X". Extract the routine name as target (e.g., "figma routine", "morning routine", "export flow").
- "record_stop" = user is done recording. Examples: "stop recording", "that's it", "done recording", "save it", "end recording". Target = "".
- "replay" = user wants Halo to PLAY BACK a saved routine. Target = the routine name. Examples: "do my figma routine", "run my morning routine", "play my export flow", "do my X". Extract the routine name.
- "watch_video" = user wants Halo to LEARN from an EXTERNAL tutorial video (YouTube link or local file already on their clipboard or disk). Target = the routine name to save it as. The URL/path itself will be read from the clipboard — do NOT put the URL in target.
  MANDATORY TRIGGER WORDS: the utterance MUST contain at least one of these concrete verbs referencing an external video source:
    - "watch this" / "watch the" / "watch a"  (followed by video/tutorial/youtube)
    - "learn this" / "learn from this"
    - "study this"
    - "look at this video" / "look at this tutorial"
    - "from this video" / "from the video"
    - "see this tutorial" (whisper mishears "save" as "see")
    - "remember this video" / "remember this tutorial"
  AND it MUST contain a save/name phrase:
    - "save as", "save this as", "save it as"
    - "call it", "name it", "called"
    - "as my X"
  If BOTH of those are not present, this is NOT watch_video. Mumbled fragments like "save, save it as, you know, save it as, usually" do NOT qualify — they lack the external-video reference. Return intent="navigate" with empty target for such utterances.
  Triggering phrases (handle ALL of these patterns and similar variations):
  - "watch this tutorial and save it as X"
  - "watch this video and save as my X"
  - "learn this video as X" / "learn from this tutorial as X"
  - "remember this video as X" / "remember this tutorial as X"
  - "study this and save as X"
  - "watch this youtube and call it X"
  - "watch this and name it X"
  - "see this tutorial and save as X" (whisper sometimes hears "see" instead of "save")
  - "look at this video and save as X"
  - "from this video make a routine called X"
  - "make a routine from this video called X"
  - "can you watch this thing and save it as my X"
  - "watch the video on my clipboard and save as X"
  - even garbled forms like "watch this tutorial and see if this is my X" (Whisper misheard "save as")
  Extract ONLY the name from the trailing "as/called/named X" portion. Strip "my", strip trailing "routine"/"workflow"/"flow".
  Examples:
  - "watch this tutorial and save it as my export flow" → target="export flow"
  - "learn this video as figma routine" → target="figma"
  - "remember this as my morning workflow" → target="morning"
  - "watch this and call it test" → target="test"

IMPORTANT: If the user says "insert X", "add X", "change X", "create X", "delete X", "how to X" — that is ALWAYS "guide", never "navigate".
IMPORTANT: "stop" vs "shutdown" — "stop this" = stop. "goodbye I'm done" = shutdown. "cancel" = stop. "go away" = shutdown. "not this" = stop. "that's all for today" = shutdown.
IMPORTANT: "record my X" / "watch me do X" = record (not guide). "do my X routine" / "run my X" / "play my X" = replay (not guide). These are macro commands, not new tasks to plan.
IMPORTANT: For record/replay, strip filler words from target — "record my figma routine" → target "figma routine", "do my morning workflow" → target "morning workflow".
IMPORTANT: "watch this tutorial/video and save as X" = watch_video (not record). "watch me do X" = record. Distinguish: "watch THIS" = external video learning, "watch ME" = recording my clicks.

SUPER CRITICAL DISAMBIGUATION RULE for record vs watch_video:
The decision depends on TWO independent signals — apply them in this exact order:

(A) Does the utterance reference an EXTERNAL VIDEO that already exists?
    External-video signals (any of these):
    - "this tutorial", "this video", "this youtube", "this clip", "this link"
    - "the tutorial", "the video", "the youtube link", "the clip", "the link"
    - "from this video", "from the video", "this youtube tutorial"
    - "the video on my clipboard", "the link i copied"

(B) Does the utterance reference WATCHING THE USER do something?
    User-action signals (any of these):
    - "watch me", "watch what i do", "follow my clicks"
    - "remember my", "learn my", "save my" (followed by a routine name, not a "as" clause)
    - bare "record my X routine" / "record my X" with no external reference

DECISION:
- (A) is true → ALWAYS "watch_video", regardless of what verb the user used (record / watch / learn / remember / study / save). The presence of an external-video reference ALWAYS overrides any "record my" interpretation.
- (A) is false AND (B) is true → "record"
- Both false → fall back to default rules

EXAMPLES (study these carefully):
- "record my usual figma routine"
   → (A) false (no "this/the tutorial"), (B) true ("record my X routine") → intent="record", target="usual figma"
- "watch me do my morning workflow"
   → (A) false, (B) true ("watch me") → intent="record", target="morning"
- "remember this as my export flow"
   → (A) false (no external ref), (B) true ("remember") → intent="record", target="export flow"

- "record this tutorial and save it as my export"
   → (A) TRUE ("this tutorial"), (B) false → intent="watch_video", target="export" (NOT record!)
- "okay now record this, watch this tutorial and save as X"
   → (A) TRUE ("this tutorial"), (B) false → intent="watch_video", target="X"
- "learn from this video and call it my figma flow"
   → (A) TRUE ("this video"), (B) false → intent="watch_video", target="figma flow"
- "study this youtube link as my export master"
   → (A) TRUE ("this youtube"), (B) false → intent="watch_video", target="export master"
- "save the tutorial on my clipboard as test"
   → (A) TRUE ("the tutorial on my clipboard"), (B) false → intent="watch_video", target="test"`,
        },
        {
          role: "user",
          content: transcript,
        },
      ],
      temperature: 0.1,
      max_tokens: 256,
    });

    const raw = completion.choices[0]?.message?.content || "{}";
    const jsonMatch = raw.match(/\{[\s\S]*\}/);
    let parsed: { intent: string; target: string; relation?: string } = { intent: "navigate", target: "", relation: "none" };
    if (jsonMatch) {
      try {
        parsed = JSON.parse(jsonMatch[0]);
      } catch {
        // fallback
      }
    }

    res.status(200).json(parsed);
  } catch (error: unknown) {
    const message = error instanceof Error ? error.message : "Unknown error";
    console.error("Parse command error:", message);
    res.status(500).json({ error: "Command parsing failed", detail: message });
  }
}
