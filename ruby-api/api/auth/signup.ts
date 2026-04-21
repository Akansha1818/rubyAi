/**
 * POST /api/auth/signup
 * Body: { email, password }
 * Returns: { access_token, refresh_token, user: { id, email } }
 */
import type { Request, Response } from "express";
import { supabaseAdmin } from "../../lib/supabase";

export default async function handler(req: Request, res: Response) {
  const { email, password } = req.body || {};
  if (!email || !password) {
    return res.status(400).json({ error: "Email and password are required" });
  }
  if (password.length < 6) {
    return res.status(400).json({ error: "Password must be at least 6 characters" });
  }

  try {
    const { data, error } = await supabaseAdmin.auth.signUp({
      email,
      password,
    });

    if (error) {
      return res.status(400).json({ error: error.message });
    }

    // If email confirmation is enabled, session may be null
    if (!data.session) {
      return res.json({
        access_token: "",
        refresh_token: "",
        user: { id: data.user?.id || "", email: data.user?.email || "" },
        message: "Check your email for a confirmation link.",
      });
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
    return res.status(500).json({ error: err.message || "Signup failed" });
  }
}
