/**
 * POST /api/auth/signin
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

  try {
    const { data, error } = await supabaseAdmin.auth.signInWithPassword({
      email,
      password,
    });

    if (error) {
      return res.status(401).json({ error: error.message });
    }

    // Bump last_active
    if (data.user) {
      await supabaseAdmin
        .from("profiles")
        .update({ last_active: new Date().toISOString() })
        .eq("id", data.user.id);
    }

    return res.json({
      access_token: data.session?.access_token || "",
      refresh_token: data.session?.refresh_token || "",
      user: {
        id: data.user?.id || "",
        email: data.user?.email || "",
      },
    });
  } catch (err: any) {
    return res.status(500).json({ error: err.message || "Signin failed" });
  }
}
