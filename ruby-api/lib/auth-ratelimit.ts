/**
 * Stricter rate limits for auth endpoints. Two dimensions per key:
 *   - IP address (prevents a single attacker from brute-forcing many accounts)
 *   - IP + email (prevents an attacker from brute-forcing one specific account)
 *
 * A request is allowed only if BOTH dimensions are under budget.
 * Budgets are chosen per endpoint kind:
 *   signin:      5 attempts / 10 min per IP+email, 20 / 10 min per IP
 *   signup:      3 attempts / hour per IP+email, 10 / hour per IP
 *   verify-otp:  5 attempts / 10 min per IP+email, 20 / 10 min per IP
 *   resend-otp:  3 attempts / hour per IP+email, 10 / hour per IP
 *   oauth-start: 20 / 10 min per IP
 *
 * In-memory store is fine at current scale. When ruby-api scales to multiple
 * instances, swap for Upstash Redis.
 */
import type { Request, Response, NextFunction } from "express";

type Kind =
  | "signin"
  | "signup"
  | "verify-otp"
  | "resend-otp"
  | "oauth-start"
  | "forgot-password"
  | "reset-password";

interface Budget {
  ipWindowMs: number;
  ipMax: number;
  pairWindowMs: number;
  pairMax: number;
}

const BUDGETS: Record<Kind, Budget> = {
  "signin":      { ipWindowMs: 10 * 60_000, ipMax: 20, pairWindowMs: 10 * 60_000, pairMax: 5 },
  "signup":      { ipWindowMs: 60 * 60_000, ipMax: 10, pairWindowMs: 60 * 60_000, pairMax: 3 },
  "verify-otp":  { ipWindowMs: 10 * 60_000, ipMax: 20, pairWindowMs: 10 * 60_000, pairMax: 5 },
  "resend-otp":  { ipWindowMs: 60 * 60_000, ipMax: 10, pairWindowMs: 60 * 60_000, pairMax: 3 },
  "oauth-start": { ipWindowMs: 10 * 60_000, ipMax: 20, pairWindowMs: 10 * 60_000, pairMax: 20 },
  "forgot-password": { ipWindowMs: 60 * 60_000, ipMax: 10, pairWindowMs: 60 * 60_000, pairMax: 3 },
  "reset-password":  { ipWindowMs: 10 * 60_000, ipMax: 20, pairWindowMs: 10 * 60_000, pairMax: 5 },
};

interface Entry {
  count: number;
  resetAt: number;
}

const store = new Map<string, Entry>();

// Periodic sweep — cheap, keeps the map bounded
setInterval(() => {
  const now = Date.now();
  for (const [k, e] of Array.from(store.entries())) {
    if (now > e.resetAt) store.delete(k);
  }
}, 5 * 60_000);

function bump(key: string, windowMs: number, max: number): { allowed: boolean; retryAfterSec: number } {
  const now = Date.now();
  const e = store.get(key);
  if (!e || now > e.resetAt) {
    store.set(key, { count: 1, resetAt: now + windowMs });
    return { allowed: true, retryAfterSec: 0 };
  }
  e.count++;
  if (e.count > max) {
    const retry = Math.ceil((e.resetAt - now) / 1000);
    return { allowed: false, retryAfterSec: retry };
  }
  return { allowed: true, retryAfterSec: 0 };
}

function clientIp(req: Request): string {
  // Vercel + most proxies set x-forwarded-for; fall back to socket address
  const xff = (req.headers["x-forwarded-for"] as string) || "";
  if (xff) return xff.split(",")[0].trim();
  return req.socket.remoteAddress || "unknown";
}

export function authRateLimit(kind: Kind) {
  const budget = BUDGETS[kind];
  return function (req: Request, res: Response, next: NextFunction) {
    const ip = clientIp(req);
    const email = String((req.body && req.body.email) || "").trim().toLowerCase();

    const ipResult = bump(`${kind}:ip:${ip}`, budget.ipWindowMs, budget.ipMax);
    if (!ipResult.allowed) {
      res.setHeader("Retry-After", String(ipResult.retryAfterSec));
      return res.status(429).json({
        error: "Too many requests from your network. Please try again later.",
        retry_after: ipResult.retryAfterSec,
      });
    }

    if (email) {
      const pairResult = bump(
        `${kind}:pair:${ip}:${email}`,
        budget.pairWindowMs,
        budget.pairMax,
      );
      if (!pairResult.allowed) {
        res.setHeader("Retry-After", String(pairResult.retryAfterSec));
        return res.status(429).json({
          error: "Too many attempts for this email. Please wait before retrying.",
          retry_after: pairResult.retryAfterSec,
        });
      }
    }

    next();
  };
}
