import type { VercelRequest, VercelResponse } from "@vercel/node";
import { groq } from "../lib/groq";
import { validateRequest } from "../lib/validate";

export default async function handler(req: VercelRequest, res: VercelResponse) {
  if (!validateRequest(req, res, ["screenshot_base64", "active_app"])) return;

  const { screenshot_base64, active_app } = req.body as {
    screenshot_base64: string;
    active_app: string;
  };

  try {
    const completion = await groq.chat.completions.create({
      model: "meta-llama/llama-4-scout-17b-16e-instruct",
      messages: [
        {
          role: "user",
          content: [
            {
              type: "text",
              text: `You are a UI element detector. Look at this screenshot of ${active_app}. Return ONLY a JSON array, no other text: [{"label": string, "x": number, "y": number, "width": number, "height": number}]. Include all visible buttons, tabs, menus, icons, text fields with their approximate pixel coordinates relative to the screenshot.`,
            },
            {
              type: "image_url",
              image_url: {
                url: `data:image/png;base64,${screenshot_base64}`,
              },
            },
          ],
        },
      ],
      temperature: 0.1,
      max_tokens: 4096,
    });

    const raw = completion.choices[0]?.message?.content || "[]";

    // Extract JSON array from response (handle markdown code blocks)
    const jsonMatch = raw.match(/\[[\s\S]*\]/);
    let elements: unknown[] = [];
    if (jsonMatch) {
      try {
        elements = JSON.parse(jsonMatch[0]);
      } catch {
        elements = [];
      }
    }

    res.status(200).json({ elements });
  } catch (error: unknown) {
    const message = error instanceof Error ? error.message : "Unknown error";
    console.error("Vision API error:", message);
    res.status(500).json({ error: "Vision processing failed", detail: message });
  }
}
