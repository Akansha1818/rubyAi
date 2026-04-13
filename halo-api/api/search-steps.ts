import type { VercelRequest, VercelResponse } from "@vercel/node";
import { groq } from "../lib/groq";
import { validateRequest } from "../lib/validate";

export default async function handler(req: VercelRequest, res: VercelResponse) {
  if (!validateRequest(req, res, ["app_name", "command", "ui_element_names"])) return;

  const { app_name, command, ui_element_names } = req.body as {
    app_name: string;
    command: string;
    ui_element_names: string[];
  };

  try {
    const elementList = ui_element_names.join(", ");

    // Use Groq with a detailed system prompt that has deep software knowledge
    const completion = await groq.chat.completions.create({
      model: "llama-3.3-70b-versatile",
      messages: [
        {
          role: "system",
          content: `You are an expert at using ALL desktop software — DaVinci Resolve, Photoshop, Blender, Premiere Pro, After Effects, FL Studio, Ableton, VS Code, Chrome, Word, Excel, and every other app.

You know the EXACT menu paths, button names, and keyboard shortcuts for every app.

Generate step-by-step UI instructions. Rules:
1. Each step is a SHORT action: "Click X", "Go to Menu > Submenu > Item", "Press Ctrl+X", "Type X in the search box"
2. Maximum 4 steps
3. The app is ALREADY OPEN. NEVER say "Open the app" or "Click on the app". Start with the FIRST action inside the app.
4. Pick target_elements from this list of visible UI elements: [${elementList}]
5. If the needed element isn't visible (inside a menu/submenu), use the parent element that opens it
6. NEVER use empty target_elements — always pick the closest match from the list
7. Be SPECIFIC — "Click Color tab at the bottom" not "Go to color settings"

Return ONLY: {"steps":["Click X","Select Y"],"target_elements":["X","Y"]}`,
        },
        {
          role: "user",
          content: `App: ${app_name}. Task: ${command}`,
        },
      ],
      temperature: 0.1,
      max_tokens: 300,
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
