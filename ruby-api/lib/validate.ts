import type { VercelRequest, VercelResponse } from "@vercel/node";
import { checkRateLimit } from "./ratelimit";

const MAX_BODY_SIZE = 2 * 1024 * 1024; // 2MB

const allowedOrigins = process.env.ALLOWED_ORIGINS
  ? process.env.ALLOWED_ORIGINS.split(",").map((o) => o.trim())
  : [];

export function setCorsHeaders(req: VercelRequest, res: VercelResponse): boolean {
  const origin = req.headers.origin || "";

  if (allowedOrigins.length === 0 || allowedOrigins.includes(origin)) {
    res.setHeader("Access-Control-Allow-Origin", origin || "*");
  }
  res.setHeader("Access-Control-Allow-Methods", "POST, OPTIONS");
  res.setHeader("Access-Control-Allow-Headers", "Content-Type");

  if (req.method === "OPTIONS") {
    res.status(204).end();
    return true;
  }
  return false;
}

export function validateRequest(
  req: VercelRequest,
  res: VercelResponse,
  requiredFields: string[]
): boolean {
  // CORS
  if (setCorsHeaders(req, res)) return false;

  // Method check
  if (req.method !== "POST") {
    res.status(405).json({ error: "Method not allowed" });
    return false;
  }

  // Rate limiting
  const ip =
    (req.headers["x-forwarded-for"] as string)?.split(",")[0]?.trim() ||
    req.socket?.remoteAddress ||
    "unknown";
  const { allowed, remaining } = checkRateLimit(ip);
  res.setHeader("X-RateLimit-Remaining", remaining.toString());

  if (!allowed) {
    res.status(429).json({ error: "Rate limit exceeded" });
    return false;
  }

  // Body size check
  const contentLength = parseInt(req.headers["content-length"] || "0", 10);
  if (contentLength > MAX_BODY_SIZE) {
    res.status(413).json({ error: "Payload too large (max 2MB)" });
    return false;
  }

  // Required fields
  const body = req.body;
  if (!body || typeof body !== "object") {
    res.status(400).json({ error: "Invalid JSON body" });
    return false;
  }

  for (const field of requiredFields) {
    if (!(field in body) || body[field] === undefined || body[field] === null) {
      res.status(400).json({ error: `Missing required field: ${field}` });
      return false;
    }
  }

  return true;
}
