
import type { Request, Response } from "express";
import { supabaseAnon, supabaseUrl } from "../../lib/supabase";

export default async function handler(req: Request, res: Response) {
  const provider = (req.query.provider as string) || "google";
  const state = (req.query.state as string) || "";
  const port = (req.query.port as string) || "";

  if (!state || !port) {
    return res.status(400).send("Missing state or port parameter");
  }

  const redirectTo = `${req.protocol}://${req.get("host")}/api/auth/oauth/callback?desktop_state=${encodeURIComponent(state)}&desktop_port=${encodeURIComponent(port)}`;

  try {
    const { data, error } = await supabaseAnon.auth.signInWithOAuth({
      provider: provider as any,
      options: {
        redirectTo,
        skipBrowserRedirect: true,
      },
    });

    if (error || !data.url) {
      return res.status(500).send(`OAuth error: ${error?.message || "no URL returned"}`);
    }

    return res.redirect(data.url);
  } catch (err: any) {
    return res.status(500).send(`OAuth start failed: ${err.message}`);
  }
}
