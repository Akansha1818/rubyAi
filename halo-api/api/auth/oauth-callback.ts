/**
 * GET /api/auth/oauth/callback
 *
 * Supabase redirects here after Google OAuth. The tokens are in the
 * URL hash fragment (#access_token=...&refresh_token=...) which the
 * browser can read but the server can't (hash fragments are client-only).
 *
 * So we serve a tiny HTML page with client-side JS that:
 * 1. Reads the hash fragment
 * 2. Redirects to http://127.0.0.1:<port>/callback?access_token=...&state=...
 *    on the desktop app's local listener
 *
 * The desktop_state and desktop_port params were threaded through the
 * OAuth flow via the redirectTo URL.
 */
import type { Request, Response } from "express";

export default async function handler(req: Request, res: Response) {
  const state = (req.query.desktop_state as string) || "";
  const port = (req.query.desktop_port as string) || "";

  // Serve a self-extracting HTML page
  const html = `<!DOCTYPE html>
<html>
<head><title>Halo — signing in...</title></head>
<body style="font-family: 'Segoe UI', sans-serif; text-align: center; padding: 80px 40px; background: #F6F2EC; color: #1C1A17;">
  <h2>Signing you in to Halo...</h2>
  <p id="status" style="color: #7A7268;">Transferring session to the desktop app...</p>
  <script>
    (function() {
      // Supabase puts tokens in the hash fragment: #access_token=...&refresh_token=...
      var hash = window.location.hash.substring(1);
      var params = new URLSearchParams(hash);
      var accessToken = params.get('access_token') || '';
      var refreshToken = params.get('refresh_token') || '';
      var state = ${JSON.stringify(state)};
      var port = ${JSON.stringify(port)};

      if (!accessToken) {
        document.getElementById('status').textContent = 'No token received. Please try again.';
        document.getElementById('status').style.color = '#DC2626';
        return;
      }

      // Redirect to the desktop app's local listener
      var url = 'http://127.0.0.1:' + port + '/callback'
        + '?access_token=' + encodeURIComponent(accessToken)
        + '&refresh_token=' + encodeURIComponent(refreshToken)
        + '&state=' + encodeURIComponent(state);

      window.location.href = url;
    })();
  </script>
</body>
</html>`;

  res.setHeader("Content-Type", "text/html");
  return res.send(html);
}
