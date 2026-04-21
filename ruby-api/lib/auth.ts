/**
 * Auth middleware for protected routes.
 *
 * Extracts `Authorization: Bearer <token>` from the request,
 * verifies it against Supabase, and attaches `req.user` with
 * {id, email}. Returns 401 if missing or invalid.
 */

import type { Request, Response, NextFunction } from "express";
import { supabaseAdmin } from "./supabase";

export interface AuthUser {
  id: string;
  email: string;
}

// Extend Express Request to carry user info
declare global {
  namespace Express {
    interface Request {
      user?: AuthUser;
    }
  }
}

export async function requireAuth(req: Request, res: Response, next: NextFunction) {
  const header = req.headers.authorization || "";
  const token = header.startsWith("Bearer ") ? header.slice(7).trim() : "";

  if (!token) {
    return res.status(401).json({ error: "Missing Authorization header" });
  }

  try {
    const { data, error } = await supabaseAdmin.auth.getUser(token);
    if (error || !data?.user) {
      return res.status(401).json({ error: "Invalid or expired token" });
    }
    req.user = {
      id: data.user.id,
      email: data.user.email || "",
    };
    next();
  } catch (err) {
    return res.status(401).json({ error: "Auth verification failed" });
  }
}
