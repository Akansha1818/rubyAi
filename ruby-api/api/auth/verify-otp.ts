/**
 * POST /api/auth/verify-otp
 * Body: { email, token } — token is the 6-digit code from the signup email
 * Returns: { access_token, refresh_token, user: { id, email } }
 *
 * Called by the Ruby desktop client after a signup whose `needs_verification`
 * flag was true. Supabase must be configured with an OTP-style email template
 * (Auth → Email Templates → Confirm signup → use `{{ .Token }}` not the link).
 */
import type { Request, Response } from "express";
import { supabaseAdmin } from "../../lib/supabase";

export default async function handler(req: Request, res: Response) {
  const { email, token } = req.body || {};
  if (!email || !token) {
    return res.status(400).json({ error: "Email and code are required" });
  }
  const code = String(token).replace(/\s+/g, "");
  if (!/^\d{6}$/.test(code)) {
    return res.status(400).json({ error: "Enter the 6-digit code from your email." });
  }

  try {
    const { data, error } = await supabaseAdmin.auth.verifyOtp({
      email,
      token: code,
      type: "signup",
    });
    if (error) {
      return res.status(400).json({ error: error.message || "Invalid code" });
    }
    if (!data.session) {
      return res.status(400).json({ error: "Verification succeeded but no session was returned." });
    }
    return res.json({
      access_token: data.session.access_token,
      refresh_token: data.session.refresh_token,
      user: {
        id: data.user?.id || "",
        email: data.user?.email || "",
      },
    });
  } catch (err: any) {
    return res.status(500).json({ error: err.message || "Verification failed" });
  }
}
