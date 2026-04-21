/**
 * POST /api/auth/signin
 * Body: { email, password }
 * Returns: { access_token, refresh_token, user: { id, email } }
 *
 * On failure, tries to give a specific reason instead of the generic
 * "Invalid login credentials" Supabase returns by default:
 *   - "no_account"       → no user with that email
 *   - "oauth_only"       → user signed up via Google/Apple, has no password
 *   - "wrong_password"   → user exists with a password but it didn't match
 *   - "unverified"       → user exists but email not yet confirmed (OTP flow)
 */
import type { Request, Response } from "express";
import { supabaseAdmin } from "../../lib/supabase";

async function lookupUserByEmail(email: string) {
  // admin.listUsers doesn't support filtering by email, so we paginate.
  // Real projects should add a lightweight RPC or a profiles-table lookup,
  // but at early scale this is fine.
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
  const { email, password } = req.body || {};
  if (!email || !password) {
    return res.status(400).json({ error: "Email and password are required" });
  }

  try {
    const { data, error } = await supabaseAdmin.auth.signInWithPassword({
      email,
      password,
    });

    if (!error) {
      // Success — bump last_active and return the session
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
    }

    // Failure path — look up the user and diagnose
    const user = await lookupUserByEmail(email);
    if (!user) {
      return res.status(401).json({
        error: "No account found for this email. Click \"Create one\" to sign up.",
        reason: "no_account",
      });
    }

    if (!user.email_confirmed_at) {
      return res.status(401).json({
        error: "Please verify your email first. Check your inbox for the 6-digit code.",
        reason: "unverified",
        email,
      });
    }

    const provider = oauthProvider(user);
    if (!hasPasswordIdentity(user) && provider) {
      const label = provider.charAt(0).toUpperCase() + provider.slice(1);
      return res.status(401).json({
        error: `This email signed up with ${label}. Use the "Continue with ${label}" button instead.`,
        reason: "oauth_only",
        provider,
      });
    }

    return res.status(401).json({
      error: "Incorrect password. Try again or reset your password.",
      reason: "wrong_password",
    });
  } catch (err: any) {
    return res.status(500).json({ error: err.message || "Signin failed" });
  }
}
