/**
 * POST /api/auth/reset-password
 * Body: { email, token, new_password }
 *
 * Server-side flow:
 *   1. Create a short-lived anon client JUST to call verifyOtp(type: "recovery").
 *      verifyOtp needs an anon-key client — the service-role admin client
 *      returns a verified user but no session because service-role bypasses
 *      normal auth flows (root cause of the earlier "Auth session missing").
 *   2. Use supabaseAdmin.auth.admin.updateUserById() to set the new password.
 *      Because we just verified the recovery OTP we know the caller owns
 *      the email — no further session required.
 *   3. Sign the user in cleanly with signInWithPassword to get a fresh
 *      session scoped to the NEW password, and return those tokens.
 */
import type { Request, Response } from "express";
import { createClient } from "@supabase/supabase-js";
import { supabaseAdmin } from "../../lib/supabase";

export default async function handler(req: Request, res: Response) {
  const { email, token, new_password } = req.body || {};
  if (!email || !token || !new_password) {
    return res.status(400).json({ error: "Email, code, and new password are required" });
  }
  const code = String(token).replace(/\s+/g, "");
  if (!/^\d{6}$/.test(code)) {
    return res.status(400).json({ error: "Enter the 6-digit code from your email." });
  }
  if (typeof new_password !== "string" || new_password.length < 6) {
    return res.status(400).json({ error: "Password must be at least 6 characters" });
  }

  const url = process.env.SUPABASE_URL || "";
  const anon = process.env.SUPABASE_ANON_KEY || "";
  if (!url || !anon) {
    return res.status(500).json({ error: "Server misconfigured (Supabase keys missing)" });
  }

  try {
    // Step 1: verify the recovery OTP using an ANON client (not admin).
    const anonClient = createClient(url, anon, {
      auth: { persistSession: false, autoRefreshToken: false },
    });
    const { data: verifyData, error: verifyErr } = await anonClient.auth.verifyOtp({
      email,
      token: code,
      type: "recovery",
    });
    if (verifyErr || !verifyData.user) {
      return res.status(400).json({
        error: verifyErr?.message || "Invalid or expired code",
      });
    }

    // Step 2: admin-set the new password by user id.
    const { error: updateErr } = await supabaseAdmin.auth.admin.updateUserById(
      verifyData.user.id,
      { password: new_password },
    );
    if (updateErr) {
      return res.status(400).json({ error: updateErr.message || "Could not update password" });
    }

    // Step 3: sign the user in with the new password so we return a real session.
    const { data: signinData, error: signinErr } = await supabaseAdmin.auth.signInWithPassword({
      email,
      password: new_password,
    });
    if (signinErr || !signinData.session) {
      // Password did update, but auto-signin failed — tell the client to
      // sign in manually rather than returning a bogus session.
      return res.json({
        access_token: "",
        refresh_token: "",
        user: { id: verifyData.user.id, email: verifyData.user.email || "" },
        message: "Password updated. Please sign in with your new password.",
      });
    }

    return res.json({
      access_token: signinData.session.access_token,
      refresh_token: signinData.session.refresh_token,
      user: {
        id: signinData.user?.id || verifyData.user.id,
        email: signinData.user?.email || verifyData.user.email || "",
      },
    });
  } catch (err: any) {
    return res.status(500).json({ error: err.message || "Password reset failed" });
  }
}
