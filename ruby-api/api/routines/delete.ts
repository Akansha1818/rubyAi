/**
 * POST /api/routines/delete
 * Body: { name }
 * Headers: Authorization: Bearer <access_token>
 *
 * Deletes a routine by (user_id, name).
 * Protected by requireAuth.
 */
import type { Request, Response } from "express";
import { supabaseAdmin } from "../../lib/supabase";

export default async function handler(req: Request, res: Response) {
  const userId = req.user!.id;
  const { name } = req.body || {};

  if (!name) {
    return res.status(400).json({ error: "name is required" });
  }

  const { error } = await supabaseAdmin
    .from("routines")
    .delete()
    .eq("user_id", userId)
    .eq("name", name);

  if (error) {
    return res.status(500).json({ error: error.message });
  }

  return res.json({ ok: true });
}
