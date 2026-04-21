import type { VercelRequest, VercelResponse } from "@vercel/node";
import { groq } from "../lib/groq";
import { validateRequest } from "../lib/validate";

export default async function handler(req: VercelRequest, res: VercelResponse) {
  if (!validateRequest(req, res, ["app_name", "command", "ui_element_names"])) return;

  const { app_name, command, ui_element_names, current_url, page_title, web_context } = req.body as {
    app_name: string;
    command: string;
    ui_element_names: string[];
    current_url?: string;
    page_title?: string;
    web_context?: string;
  };

  try {
    const elementList = ui_element_names.join(", ");

    // Build optional context blocks from URL + fallback web search
    const urlBlock = current_url
      ? `\n\nCURRENT BROWSER PAGE:\n- URL: ${current_url}\n- Title: ${(page_title || "").slice(0, 120)}\n\nUse this to figure out EXACTLY where the user is and what the right path is FROM HERE. If the task requires navigating to a different page first, include that navigation step. If the user is already on the right page, skip straight to the action.`
      : "";

    const webBlock = web_context
      ? `\n\nRELEVANT DOCUMENTATION FROM THE WEB (use this as ground truth — it's more current than your training data):\n"""\n${String(web_context).slice(0, 3000)}\n"""`
      : "";

    // Use Groq with a detailed system prompt that has deep software knowledge
    const completion = await groq.chat.completions.create({
      model: "llama-3.3-70b-versatile",
      messages: [
        {
          role: "system",
          content: `You are an expert at using ALL desktop software and web apps — DaVinci Resolve, Photoshop, Blender, Premiere Pro, After Effects, FL Studio, Ableton, VS Code, Chrome, Word, Excel, LinkedIn, Figma, GitHub, Gmail, Notion, and every other app.

You know the EXACT menu paths, button names, keyboard shortcuts, and URL structure for every app.

Generate step-by-step UI instructions. Rules:
1. Each step is ONE ATOMIC ACTION targeting ONE element. "Click Settings", "Click Visibility", "Type X in search box", "Press Ctrl+S".
2. NEVER combine multiple clicks into one step. NEVER use ">" or "→" to chain menu items. WRONG: "Go to Settings > Visibility". RIGHT: two separate steps "Click Settings" then "Click Visibility".
3. Break every menu navigation into one step per click. "File > Save As" = TWO steps: "Click File" + "Click Save As".
4. Maximum 6 steps. Be complete — if a task needs 5 clicks, give 5 steps, don't squash them.
5. The app is ALREADY OPEN. NEVER say "Open the app" or "Click on the app". Start with the FIRST action inside the app.
6. Pick target_elements from this list of visible UI elements: [${elementList}]
7. If the needed element isn't visible (inside a menu/submenu), use the parent element that opens it — then the NEXT step targets the revealed element.
8. NEVER use empty target_elements — always pick the closest match from the list.
9. Be SPECIFIC — "Click Color tab at the bottom" not "Go to color settings".
10. For web apps, if the user is on the WRONG page for the task, the FIRST step should navigate to the correct page (e.g., "Click your profile picture" to open the Me menu on LinkedIn). Use the CURRENT BROWSER PAGE info below to figure out what step 1 should be.${urlBlock}${webBlock}

Return ONLY: {"steps":["Click X","Select Y"],"target_elements":["X","Y"]}`,
        },
        {
          role: "user",
          content: `App: ${app_name}. Task: ${command}`,
        },
      ],
      temperature: 0.1,
      max_tokens: 400,
    });

    const raw = completion.choices[0]?.message?.content || "{}";
    const jsonMatch = raw.match(/\{[\s\S]*\}/);
    if (jsonMatch) {
      try {
        const parsed = JSON.parse(jsonMatch[0]);
        return res.status(200).json({
          steps: parsed.steps || [],
          target_elements: parsed.target_elements || [],
        });
      } catch {
        // Fall through
      }
    }

    res.status(200).json({ steps: [], target_elements: [] });
  } catch (error: unknown) {
    const message = error instanceof Error ? error.message : "Unknown error";
    console.error("Search steps error:", message);
    res.status(500).json({ error: "Failed", detail: message });
  }
}
