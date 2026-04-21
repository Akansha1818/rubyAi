/**
 * GET /api/auth/oauth/start?provider=google&state=xxx&port=12345
 *
 * Redirects the user's browser to Supabase's OAuth URL for the
 * requested provider. After Google consent, Supabase redirects
 * back to /api/auth/oauth/callback which then bounces the tokens
 * to the desktop app's local listener on 127.0.0.1:<port>.
 */
import type { Request, Response } from "express";
import { supabaseAnon, supabaseUrl } from "../../lib/supabase";

export default async function handler(req: Request, res: Response) {
  const provider = (req.query.provider as string) || "google";
  const state = (req.query.state as string) || "";
  const port = (req.query.port as string) || "";

  if (!state || !port) {
    return res.status(400).send("Missing state or port parameter");
  }

  // The callback URL on OUR server — Supabase will redirect here after OAuth
  const redirectTo = `${req.protocol}://${req.get("host")}/api/auth/oauth/callback?desktop_state=${encodeURIComponent(state)}&desktop_port=${encodeURIComponent(port)}`;

  try {
    const { data, error } = await supabaseAnon.auth.signInWithOAuth({
      provider: provider as any,
      options: {
        redirectTo,
        skipBrowserRedirect: true, // we get the URL, we do the redirect
      },
    });

    if (error || !data.url) {
      return res.status(500).send(`OAuth error: ${error?.message || "no URL returned"}`);
    }

    // Redirect the user's browser to Google's consent screen
    return res.redirect(data.url);
  } catch (err: any) {
    return res.status(500).send(`OAuth start failed: ${err.message}`);
  }
}
