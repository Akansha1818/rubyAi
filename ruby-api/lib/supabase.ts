/**
 * Supabase client singletons for the Ruby API.
 *
 * - `supabaseAdmin`: uses the SERVICE_ROLE key — bypasses RLS.
 *   Used for server-side auth operations (signin, signup, refresh, profile bumps).
 *   NEVER exposed to the client.
 *
 * - `supabaseAnon`: uses the ANON key — respects RLS.
 *   Used for the OAuth redirect page (client-side JS) and for
 *   user-scoped data queries where we pass the user's JWT.
 */

import { createClient, SupabaseClient } from "@supabase/supabase-js";

const url = process.env.SUPABASE_URL || "";
const anonKey = process.env.SUPABASE_ANON_KEY || "";
const serviceKey = process.env.SUPABASE_SERVICE_ROLE_KEY || "";

if (!url || !serviceKey) {
  console.warn("[supabase] SUPABASE_URL or SUPABASE_SERVICE_ROLE_KEY missing from .env");
}

export const supabaseAdmin: SupabaseClient = createClient(url, serviceKey, {
  auth: { autoRefreshToken: false, persistSession: false },
});

export const supabaseAnon: SupabaseClient = createClient(url, anonKey, {
  auth: { autoRefreshToken: false, persistSession: false },
});

export const supabaseUrl = url;
export const supabaseAnonKey = anonKey;
