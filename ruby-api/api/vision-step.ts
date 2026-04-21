import type { VercelRequest, VercelResponse } from "@vercel/node";
import { validateRequest } from "../lib/validate";
import { groq } from "../lib/groq";

/**
 * POST /api/vision-step
 *
 * Given ONE frame from a tutorial video plus the surrounding narration,
 * return the UI element the narrator is interacting with at that moment.
 *
 * Pluggable backend via VISION_PROVIDER env var:
 *   - "gemini" = Google Gemini 2.0 Flash (free tier, recommended)
 *   - "groq"   = Groq llama-4-scout (free, lower accuracy)
 *   - "none"   = disabled, return empty (caller falls back to transcript-only)
 *
 * Request body:
 *   {
 *     frame_base64: string,       // PNG/JPG screenshot of one video frame, base64-encoded
 *     narration_context: string,  // ~5s of transcript around this moment
 *     app_name: string,           // e.g. "Figma" — helps disambiguate
 *   }
 *
 * Response:
 *   { target_element: string, confidence: number }
 *
 * The target_element is a short UI label (1-3 words) matching what Halo's
 * find_element_by_name() will look up in the live UI at replay time.
 * Confidence is 0.0-1.0 — callers can drop low-confidence results.
 */
export default async function handler(req: VercelRequest, res: VercelResponse) {
  if (!validateRequest(req, res, ["frame_base64", "narration_context", "app_name"])) return;

  const { frame_base64, narration_context, app_name } = req.body as {
    frame_base64: string;
    narration_context: string;
    app_name: string;
  };

  const provider = (process.env.VISION_PROVIDER || "gemini").toLowerCase();

  if (provider === "none") {
    return res.status(200).json({ target_element: "", confidence: 0 });
  }

  try {
    if (provider === "gemini") {
      // Retry transient Gemini errors (503 high demand, 429 rate limit, network blips)
      // with exponential backoff. If still failing, fall back to Groq vision.
      try {
        const result = await callWithRetry(
          () => callGemini(frame_base64, narration_context, app_name),
          /*attempts*/ 3,
          /*baseDelayMs*/ 700,
        );
        return res.status(200).json(result);
      } catch (geminiErr: unknown) {
        const msg = geminiErr instanceof Error ? geminiErr.message : "Unknown error";
        console.warn(`vision-step: Gemini failed after retries (${msg}), falling back to Groq`);
        try {
          const result = await callGroqVision(frame_base64, narration_context, app_name);
          return res.status(200).json({ ...result, fallback: "groq" });
        } catch (groqErr: unknown) {
          const groqMsg = groqErr instanceof Error ? groqErr.message : "Unknown error";
          console.error("vision-step: both providers failed", { gemini: msg, groq: groqMsg });
          return res.status(200).json({
            target_element: "",
            confidence: 0,
            error: `gemini: ${msg.slice(0, 200)} | groq: ${groqMsg.slice(0, 200)}`,
          });
        }
      }
    } else if (provider === "groq") {
      const result = await callWithRetry(
        () => callGroqVision(frame_base64, narration_context, app_name),
        2,
        700,
      );
      return res.status(200).json(result);
    } else {
      return res.status(400).json({ error: `Unknown VISION_PROVIDER: ${provider}` });
    }
  } catch (error: unknown) {
    const message = error instanceof Error ? error.message : "Unknown error";
    console.error("vision-step error:", message);
    // Graceful degradation: empty target means caller falls back to transcript-only
    return res.status(200).json({ target_element: "", confidence: 0, error: message });
  }
}

// ─────────────────────────────────────────────────────────────────────
// Retry helper — exponential backoff for transient errors only
// ─────────────────────────────────────────────────────────────────────

async function callWithRetry<T>(
  fn: () => Promise<T>,
  attempts: number,
  baseDelayMs: number,
): Promise<T> {
  let lastErr: unknown;
  for (let i = 0; i < attempts; i++) {
    try {
      return await fn();
    } catch (err) {
      lastErr = err;
      const msg = err instanceof Error ? err.message : String(err);
      // Only retry transient errors — 503/429/network. Don't retry 4xx auth/quota.
      const isTransient =
        /\b503\b|\b429\b|UNAVAILABLE|high demand|temporarily|timeout|ECONNRESET|fetch failed/i.test(msg);
      if (!isTransient || i === attempts - 1) {
        throw err;
      }
      const delay = baseDelayMs * Math.pow(2, i); // 700ms, 1400ms, 2800ms...
      console.warn(`vision-step: retry ${i + 1}/${attempts - 1} in ${delay}ms (${msg.slice(0, 120)})`);
      await new Promise((r) => setTimeout(r, delay));
    }
  }
  throw lastErr;
}

// ─────────────────────────────────────────────────────────────────────
// Provider: Google Gemini 2.0 Flash (free tier)
// ─────────────────────────────────────────────────────────────────────

async function callGemini(
  frame_base64: string,
  narration_context: string,
  app_name: string,
): Promise<{ target_element: string; confidence: number }> {
  const apiKey = process.env.GEMINI_API_KEY;
  if (!apiKey) throw new Error("GEMINI_API_KEY not set");

  const model = process.env.GEMINI_MODEL || "gemini-2.0-flash";
  const url = `https://generativelanguage.googleapis.com/v1beta/models/${model}:generateContent?key=${apiKey}`;

  const prompt = buildVisionPrompt(narration_context, app_name);

  const body: any = {
    contents: [
      {
        parts: [
          { text: prompt },
          {
            inline_data: {
              mime_type: "image/png",
              data: frame_base64,
            },
          },
        ],
      },
    ],
    generationConfig: {
      temperature: 0.1,
      maxOutputTokens: 512,
      responseMimeType: "application/json",
      // Disable "thinking" on 2.5-flash — we want a direct answer, not internal
      // reasoning that eats the output budget. Ignored by non-thinking models.
      thinkingConfig: { thinkingBudget: 0 },
    },
  };

  const resp = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });

  if (!resp.ok) {
    const errText = await resp.text();
    throw new Error(`Gemini ${resp.status}: ${errText.slice(0, 300)}`);
  }

  const data: any = await resp.json();
  const text: string = data?.candidates?.[0]?.content?.parts?.[0]?.text || "{}";
  return parseVisionJson(text);
}

// ─────────────────────────────────────────────────────────────────────
// Provider: Groq Llama-4-Scout (free fallback)
// ─────────────────────────────────────────────────────────────────────

async function callGroqVision(
  frame_base64: string,
  narration_context: string,
  app_name: string,
): Promise<{ target_element: string; confidence: number }> {
  const prompt = buildVisionPrompt(narration_context, app_name);

  const completion = await groq.chat.completions.create({
    model: "meta-llama/llama-4-scout-17b-16e-instruct",
    messages: [
      {
        role: "user",
        content: [
          { type: "text", text: prompt },
          {
            type: "image_url",
            image_url: { url: `data:image/png;base64,${frame_base64}` },
          },
        ],
      },
    ],
    temperature: 0.1,
    max_tokens: 256,
  });

  const raw = completion.choices[0]?.message?.content || "{}";
  return parseVisionJson(raw);
}

// ─────────────────────────────────────────────────────────────────────
// Shared prompt + parser
// ─────────────────────────────────────────────────────────────────────

function buildVisionPrompt(narration_context: string, app_name: string): string {
  return `You are analyzing a single frame from a tutorial video about the app "${app_name}".

Around the time this frame was captured, the narrator said:
"""
${narration_context.slice(0, 1000)}
"""

Task: identify the ONE UI element the narrator is clicking, selecting, or interacting with in this frame. Look for the mouse cursor, highlighted/hovered element, or an element that matches what the narration describes.

Rules:
1. target_element MUST be a short label (1-3 words) that a screen reader would announce — the literal name of the button, menu item, tab, or field.
2. ALWAYS return the STANDARD ENGLISH name of the UI element, even if the screenshot is in another language (Hindi, Spanish, Chinese, etc.). For example, if the button shows "विकल्प" (Hindi), return "Options". If it shows "Archivo" (Spanish), return "File". Microsoft Office, Adobe, browsers, and most major apps have well-known English UI element names — use those.
3. NEVER return text in non-Latin scripts (Devanagari, Chinese, Arabic, Cyrillic, etc.). The replay system can only match English UI labels.
4. If the screenshot shows a localized version of an app, mentally translate to the equivalent English label (File menu, Edit menu, View tab, Insert tab, Format menu, Tools, Options, Settings, OK, Cancel, Save, Open, etc.).
5. If you cannot identify a specific element with confidence, return an empty target_element.
6. confidence is 0.0-1.0, reflecting how sure you are.
7. Return ONLY valid JSON, no markdown, no explanation:

{"target_element": "File", "confidence": 0.9}

If nothing is being interacted with, or the frame is ambiguous:
{"target_element": "", "confidence": 0.0}

EXAMPLES:
- Screenshot shows Hindi "विकल्प" button → {"target_element": "Options", "confidence": 0.9}
- Screenshot shows Spanish "Archivo" menu → {"target_element": "File", "confidence": 0.9}
- Screenshot shows Chinese "确定" button → {"target_element": "OK", "confidence": 0.9}
- Screenshot shows English "Insert" tab → {"target_element": "Insert", "confidence": 0.9}`;
}

function parseVisionJson(raw: string): { target_element: string; confidence: number } {
  const jsonMatch = raw.match(/\{[\s\S]*\}/);
  if (!jsonMatch) return { target_element: "", confidence: 0 };
  try {
    const obj = JSON.parse(jsonMatch[0]);
    const label = String(obj.target_element || "").trim().slice(0, 40);
    let conf = Number(obj.confidence ?? 0);
    if (!Number.isFinite(conf)) conf = 0;
    conf = Math.max(0, Math.min(1, conf));
    return { target_element: label, confidence: conf };
  } catch {
    return { target_element: "", confidence: 0 };
  }
}
