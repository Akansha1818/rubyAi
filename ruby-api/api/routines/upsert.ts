/**
 * POST /api/routines/upsert
 * Body: { name, display_name, app_name, steps, resolution, times_replayed, updated_at }
 * Headers: Authorization: Bearer <access_token>
 *
 * Upserts a routine by (user_id, name). If a routine with that name
 * already exists for this user, it's overwritten. Last-write-wins.
 *
 * Protected by requireAuth.
 */
import type { Request, Response } from "express";
import { supabaseAdmin } from "../../lib/supabase";

export default async function handler(req: Request, res: Response) {
  const userId = req.user!.id;
  const { name, display_name, app_name, steps, resolution, times_replayed, updated_at } = req.body || {};

  if (!name || !steps) {
    return res.status(400).json({ error: "name and steps are required" });
  }

  const { error } = await supabaseAdmin
    .from("routines")
    .upsert(
      {
        user_id: userId,
        name,
        display_name: display_name || name,
        app_name: app_name || "",
        steps,
        resolution: resolution || "",
        times_replayed: times_replayed || 0,
        updated_at: updated_at || new Date().toISOString(),
      },
      { onConflict: "user_id,name" }
    );

  if (error) {
    return res.status(500).json({ error: error.message });
  }

  return res.json({ ok: true });
}
