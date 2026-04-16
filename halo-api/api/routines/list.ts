/**
 * GET /api/routines/list
 * Headers: Authorization: Bearer <access_token>
 * Returns: { routines: [...] }
 *
 * Protected by requireAuth.
 */
import type { Request, Response } from "express";
import { supabaseAdmin } from "../../lib/supabase";

export default async function handler(req: Request, res: Response) {
  const userId = req.user!.id;

  const { data, error } = await supabaseAdmin
    .from("routines")
    .select("name, display_name, app_name, steps, resolution, times_replayed, created_at, updated_at")
    .eq("user_id", userId)
    .order("updated_at", { ascending: false });

  if (error) {
    return res.status(500).json({ error: error.message });
  }

  return res.json({ routines: data || [] });
}
