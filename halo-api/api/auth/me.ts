/**
 * GET /api/auth/me
 * Headers: Authorization: Bearer <access_token>
 * Returns: { user: { id, email, last_active } }
 *
 * Protected by requireAuth middleware.
 */
import type { Request, Response } from "express";
import { supabaseAdmin } from "../../lib/supabase";

export default async function handler(req: Request, res: Response) {
  const user = req.user!;

  // Bump last_active
  await supabaseAdmin
    .from("profiles")
    .update({ last_active: new Date().toISOString() })
    .eq("id", user.id);

  return res.json({
    user: {
      id: user.id,
      email: user.email,
    },
  });
}
