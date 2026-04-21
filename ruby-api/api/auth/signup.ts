/**
 * POST /api/auth/signup
 * Body: { email, password }
 * Returns: { access_token, refresh_token, user: { id, email } }
 *
 * On the "email already registered" case, we look up whether the
 * existing account was created via OAuth (Google/Apple) and guide the
 * user to the right button instead of a generic error.
 */
import type { Request, Response } from "express";
import { supabaseAdmin } from "../../lib/supabase";

async function lookupUserByEmail(email: string) {
  const { data, error } = await supabaseAdmin.auth.admin.listUsers({
    page: 1,
    perPage: 200,
  });
  if (error) return null;
  const needle = email.toLowerCase();
  return data.users.find((u) => (u.email || "").toLowerCase() === needle) || null;
}

function oauthProvider(user: any): string | null {
  const ids = (user && user.identities) || [];
  const oauth = ids.find((i: any) => i && i.provider && i.provider !== "email");
  return oauth ? oauth.provider : null;
}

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
      // Special handling for the "already registered" family of errors.
      const msg = (error.message || "").toLowerCase();
      if (msg.includes("already") || msg.includes("registered") || msg.includes("exists")) {
        const user = await lookupUserByEmail(email);
        const provider = oauthProvider(user);
        if (provider) {
          const label = provider.charAt(0).toUpperCase() + provider.slice(1);
          return res.status(400).json({
            error: `An account with this email already exists via ${label}. Use the "Continue with ${label}" button to sign in.`,
            reason: "oauth_only",
            provider,
          });
        }
        return res.status(400).json({
          error: "An account with this email already exists. Try signing in instead.",
          reason: "already_exists",
        });
      }
      return res.status(400).json({ error: error.message });
    }

    // If email confirmation is enabled, session is null — signal the
    // client to show the OTP entry screen. Supabase has already sent
    // a 6-digit code (template must be configured to use {{ .Token }}).
    if (!data.session) {
      return res.json({
        needs_verification: true,
        email: data.user?.email || email,
        user: { id: data.user?.id || "", email: data.user?.email || "" },
        access_token: "",
        refresh_token: "",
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
