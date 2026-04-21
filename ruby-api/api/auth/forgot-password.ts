/**
 * POST /api/auth/forgot-password
 * Body: { email }
 * Returns: { ok: true } | { error, reason, provider? }
 *
 * Probes the user's identity list BEFORE asking Supabase to send the
 * reset email, because resetPasswordForEmail silently no-ops for
 * OAuth-only accounts (nothing to reset, no email ever leaves Supabase).
 * That produces the "I clicked send but got no email" bug.
 *
 * Behavior:
 *   - Email has password identity (or both)           → send reset email, 200 ok
 *   - Email has ONLY OAuth (google/apple) identity    → 400 with `reason: "oauth_only"`
 *   - Email doesn't exist                             → 200 ok (anti-enumeration)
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

function hasPasswordIdentity(user: any): boolean {
  const ids = (user && user.identities) || [];
  return ids.some((i: any) => i && i.provider === "email");
}

function oauthProvider(user: any): string | null {
  const ids = (user && user.identities) || [];
  const oauth = ids.find((i: any) => i && i.provider && i.provider !== "email");
  return oauth ? oauth.provider : null;
}

export default async function handler(req: Request, res: Response) {
  const { email } = req.body || {};
  if (!email) {
    return res.status(400).json({ error: "Email is required" });
  }

  try {
    const user = await lookupUserByEmail(email);

    // OAuth-only account: tell the user to sign in with the provider instead
    // of silently doing nothing.
    if (user && !hasPasswordIdentity(user)) {
      const provider = oauthProvider(user);
      if (provider) {
        const label = provider.charAt(0).toUpperCase() + provider.slice(1);
        return res.status(400).json({
          error: `This account was created with ${label}. Use the "Continue with ${label}" button to sign in — there's no password to reset.`,
          reason: "oauth_only",
          provider,
        });
      }
    }

    // If the user doesn't exist, we still return 200 (anti-enumeration).
    // Only when a resettable user exists do we actually ask Supabase to send.
    if (user && hasPasswordIdentity(user)) {
      const { error } = await supabaseAdmin.auth.resetPasswordForEmail(email);
      if (error) {
        return res.status(400).json({ error: error.message || "Could not send reset code" });
      }
    }

    return res.json({ ok: true });
  } catch (err: any) {
    return res.status(500).json({ error: err.message || "Forgot password failed" });
  }
}
