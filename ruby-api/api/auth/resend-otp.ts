/**
 * POST /api/auth/resend-otp
 * Body: { email }
 * Returns: { ok: true } or { error: "..." }
 *
 * Re-sends the signup confirmation email (6-digit OTP) for a user whose
 * original code expired or was lost. No-op if the user is already
 * confirmed — Supabase returns 200 in that case which we pass through.
 */
import type { Request, Response } from "express";
import { supabaseAdmin } from "../../lib/supabase";

export default async function handler(req: Request, res: Response) {
  const { email } = req.body || {};
  if (!email) {
    return res.status(400).json({ error: "Email is required" });
  }
  try {
    const { error } = await supabaseAdmin.auth.resend({
      type: "signup",
      email,
    });
    if (error) {
      return res.status(400).json({ error: error.message || "Could not resend" });
    }
    return res.json({ ok: true });
  } catch (err: any) {
    return res.status(500).json({ error: err.message || "Resend failed" });
  }
}
