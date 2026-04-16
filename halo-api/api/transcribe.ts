import type { VercelRequest, VercelResponse } from "@vercel/node";
import { groq } from "../lib/groq";
import { validateRequest } from "../lib/validate";

/**
 * POST /api/transcribe
 *
 * Accepts a base64-encoded audio file from the desktop client and
 * forwards it to Groq's whisper-large-v3 endpoint. Uses the rotating
 * Groq key pool — if one key hits a quota, the next is tried transparently.
 *
 * Request body:
 *   {
 *     audio_base64: string,   // base64 of a wav or mp3 file
 *     format: "wav" | "mp3",
 *     prompt?: string,        // Whisper initial_prompt (learned vocab, app names, etc.)
 *     language?: string,      // defaults to "en"
 *   }
 *
 * Response:
 *   { text: string, segments?: [{start, end, text}] }
 */
export default async function handler(req: VercelRequest, res: VercelResponse) {
  if (!validateRequest(req, res, ["audio_base64"])) return;

  const {
    audio_base64,
    format = "wav",
    prompt = "",
    language = "en",
  } = req.body as {
    audio_base64: string;
    format?: string;
    prompt?: string;
    language?: string;
  };

  if (!audio_base64 || audio_base64.length < 100) {
    return res.status(400).json({ error: "audio_base64 missing or too short" });
  }

  try {
    // Decode base64 into a Buffer, wrap in a File the Groq SDK can accept
    const audioBytes = Buffer.from(audio_base64, "base64");
    const mimeTypes: Record<string, string> = {
      mp3: "audio/mpeg",
      wav: "audio/wav",
      ogg: "audio/ogg",
      opus: "audio/ogg",
      m4a: "audio/mp4",
      webm: "audio/webm",
      flac: "audio/flac",
    };
    const mimeType = mimeTypes[format] || "audio/wav";
    // Groq accepts formats by filename extension — must match the actual content
    const filename = `audio.${format}`;

    // The Groq SDK follows OpenAI's SDK shape: audio.transcriptions.create
    // expects a File-like object. Node 20+ has a global File class.
    // Fall back to a Blob wrapper for older runtimes.
    let fileLike: any;
    if (typeof File !== "undefined") {
      fileLike = new File([audioBytes], filename, { type: mimeType });
    } else {
      // Minimal polyfill — Groq SDK accepts { stream, name } via toFile helper
      // but we keep it simple with a Blob
      const { Blob } = await import("node:buffer");
      fileLike = new Blob([audioBytes], { type: mimeType });
      (fileLike as any).name = filename;
    }

    const result: any = await groq.audio.transcriptions.create({
      file: fileLike,
      model: "whisper-large-v3",
      response_format: "verbose_json",
      language: language || "en",
      prompt: prompt || undefined,
      temperature: 0,
    });

    // verbose_json has .text and .segments
    const text = String(result.text || "").trim();
    const segments = Array.isArray(result.segments)
      ? result.segments.map((s: any) => ({
          start: Number(s.start) || 0,
          end: Number(s.end) || 0,
          text: String(s.text || "").trim(),
        }))
      : [];

    return res.status(200).json({ text, segments });
  } catch (error: unknown) {
    const message = error instanceof Error ? error.message : "Unknown error";
    console.error("transcribe error:", message);
    // Return empty transcript so the client can fall through gracefully
    // instead of crashing on a transient failure.
    return res.status(200).json({ text: "", segments: [], error: message });
  }
}
