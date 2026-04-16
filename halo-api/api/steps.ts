import type { VercelRequest, VercelResponse } from "@vercel/node";
import { groq } from "../lib/groq";
import { validateRequest } from "../lib/validate";

export default async function handler(req: VercelRequest, res: VercelResponse) {
  if (!validateRequest(req, res, ["app_name", "command"])) return;

  const { app_name, command, ui_element_names, current_url, page_title, web_context } = req.body as {
    app_name: string;
    command: string;
    screenshot_base64?: string;
    ui_element_names?: string[];
    current_url?: string;
    page_title?: string;
    web_context?: string;
  };

  try {
    const elementList = ui_element_names?.length
      ? ui_element_names.join(", ")
      : "none available";

    const urlBlock = current_url
      ? `\n\nCURRENT BROWSER PAGE:\n- URL: ${current_url}\n- Title: ${(page_title || "").slice(0, 120)}\n\nUse this to give steps relative to where the user CURRENTLY is. If they're already on the correct page, skip navigation. If they're on the wrong page, the first step should navigate.`
      : "";

    const webBlock = web_context
      ? `\n\nFRESH DOCUMENTATION FROM THE WEB (use as ground truth — more current than your training):\n"""\n${String(web_context).slice(0, 3000)}\n"""`
      : "";

    const completion = await groq.chat.completions.create({
      model: "llama-3.3-70b-versatile",
      messages: [
        {
          role: "system",
          content: `You generate step-by-step UI instructions for desktop apps and web apps. You MUST follow these rules EXACTLY:

1. Each step MUST be a short action: "Click X", "Type X", "Press Ctrl+X", "Select X". Never narrate like "The user wants to...".
2. Maximum 4 steps.
3. Each step MUST have a target_element — the exact clickable thing.
4. target_element MUST be picked from this list of real UI elements currently visible: [${elementList}]
5. If the element needed is NOT in the list (e.g. it appears after clicking a menu), use the PARENT element that opens it. For example, if "Keyboard Shortcuts" is not in the list but "Manage" is, the step is "Click Manage, then select Keyboard Shortcuts" with target "Manage".
6. NEVER return empty target_elements. Every step needs one.
7. For web apps, use the CURRENT BROWSER PAGE info to decide whether step 1 should navigate or jump straight to the action.${urlBlock}${webBlock}

Return ONLY valid JSON:
{"steps":["Click X","Type Y"],"target_elements":["X","Y"]}`,
        },
        {
          role: "user",
          content: `App: ${app_name}. Task: ${command}`,
        },
      ],
      temperature: 0.1,
      max_tokens: 512,
    });

    const raw = completion.choices[0]?.message?.content || "{}";
    const jsonMatch = raw.match(/\{[\s\S]*\}/);
    if (jsonMatch) {
      try {
        const parsed = JSON.parse(jsonMatch[0]);
        const steps = parsed.steps || [];
        const targets = parsed.target_elements || [];

        // Validate: reject if steps look like narration
        const validSteps = steps.filter((s: string) =>
          s && !s.toLowerCase().startsWith("the user")
        );

        if (validSteps.length > 0) {
          return res.status(200).json({
            steps: validSteps,
            target_elements: targets.slice(0, validSteps.length),
          });
        }
      } catch {
        // Fall through
      }
    }

    res.status(200).json({ steps: [], target_elements: [] });
  } catch (error: unknown) {
    const message = error instanceof Error ? error.message : "Unknown error";
    console.error("Steps API error:", message);
    res.status(500).json({ error: "Steps generation failed", detail: message });
  }
}
