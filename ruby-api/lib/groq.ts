// Rotating-key Groq client.
//
// Supports up to 15 Groq API keys from the environment:
//   GROQ_API_KEY     (legacy / fallback)
//   GROQ_API_KEY_1, GROQ_API_KEY_2, ..., GROQ_API_KEY_15
//
// On every request, the wrapper picks a key from the pool. If a key hits
// a rate-limit / quota error (429) or fails with any transient error, it's
// temporarily marked "cooling down" and the next key is tried automatically.
// A key becomes usable again after COOLDOWN_MS.
//
// Public surface matches the old `groq` export so existing endpoints work
// unchanged: `groq.chat.completions.create(...)`, `groq.audio.transcriptions.create(...)`, etc.

import Groq from "groq-sdk";

const MAX_KEYS = 15;
const COOLDOWN_MS = 60_000; // 60 seconds — enough for most RPM resets

interface KeyEntry {
  key: string;
  label: string;
  cooldownUntil: number;
  requestCount: number;
  lastError: string | null;
}

function loadKeys(): KeyEntry[] {
  const keys: KeyEntry[] = [];

  // Primary (legacy name)
  const primary = process.env.GROQ_API_KEY;
  if (primary && primary.length > 10) {
    keys.push({
      key: primary,
      label: "GROQ_API_KEY",
      cooldownUntil: 0,
      requestCount: 0,
      lastError: null,
    });
  }

  // Numbered keys
  for (let i = 1; i <= MAX_KEYS; i++) {
    const envName = `GROQ_API_KEY_${i}`;
    const value = process.env[envName];
    if (value && value.length > 10) {
      // Skip duplicates of the primary key
      if (!keys.some((k) => k.key === value)) {
        keys.push({
          key: value,
          label: envName,
          cooldownUntil: 0,
          requestCount: 0,
          lastError: null,
        });
      }
    }
  }

  if (keys.length === 0) {
    throw new Error(
      "No Groq API keys found. Set GROQ_API_KEY or GROQ_API_KEY_1..15 in .env"
    );
  }

  console.log(`[groq] Loaded ${keys.length} API key(s)`);
  return keys;
}

const pool = loadKeys();
let rotationIndex = 0;

/**
 * Get the next available key index (round-robin, skipping cooling keys).
 * Returns -1 if ALL keys are in cooldown.
 */
function pickKeyIndex(): number {
  const now = Date.now();
  for (let attempt = 0; attempt < pool.length; attempt++) {
    const idx = (rotationIndex + attempt) % pool.length;
    if (pool[idx].cooldownUntil <= now) {
      rotationIndex = (idx + 1) % pool.length;
      return idx;
    }
  }
  return -1;
}

function markKeyCooling(idx: number, error: string) {
  const entry = pool[idx];
  entry.cooldownUntil = Date.now() + COOLDOWN_MS;
  entry.lastError = error.slice(0, 200);
  console.warn(
    `[groq] key ${entry.label} cooling down: ${error.slice(0, 120)}`
  );
}

function isRetryable(err: unknown): boolean {
  const msg = err instanceof Error ? err.message : String(err);
  return /\b(429|rate.?limit|quota|exhausted|UNAVAILABLE|overloaded|temporarily)\b/i.test(
    msg
  );
}

/**
 * Build a one-shot Groq client pinned to a specific key. We make a fresh
 * client per call because each key has its own auth header.
 */
function clientFor(key: string): Groq {
  return new Groq({ apiKey: key });
}

/**
 * Proxy that mirrors the official Groq client's shape but transparently
 * rotates keys on failure. Each method call walks every healthy key until
 * one succeeds or all fail.
 */
function createRotatingProxy() {
  // Shape we care about: .chat.completions.create(...) and .audio.transcriptions.create(...)
  const paths: Array<string[]> = [
    ["chat", "completions", "create"],
    ["audio", "transcriptions", "create"],
    ["audio", "translations", "create"],
    ["embeddings", "create"],
    ["models", "list"],
  ];

  const proxy: any = {};

  for (const path of paths) {
    let node = proxy;
    for (let i = 0; i < path.length - 1; i++) {
      const seg = path[i];
      if (!node[seg]) node[seg] = {};
      node = node[seg];
    }
    const leaf = path[path.length - 1];
    node[leaf] = async (...args: any[]) => {
      let lastErr: unknown = null;
      for (let attempt = 0; attempt < pool.length; attempt++) {
        const idx = pickKeyIndex();
        if (idx === -1) {
          throw lastErr || new Error("All Groq keys are cooling down");
        }
        const entry = pool[idx];
        try {
          const client = clientFor(entry.key);
          // Walk the client to the leaf method matching `path`
          let target: any = client;
          for (const seg of path.slice(0, -1)) target = target[seg];
          const result = await target[leaf](...args);
          entry.requestCount++;
          return result;
        } catch (err) {
          lastErr = err;
          if (isRetryable(err)) {
            markKeyCooling(idx, err instanceof Error ? err.message : String(err));
            continue; // try next key
          }
          // Non-retryable (400, auth, malformed request) → bail immediately
          throw err;
        }
      }
      throw lastErr || new Error("All Groq keys failed");
    };
  }

  return proxy;
}

export const groq = createRotatingProxy() as Groq;

/** Debug helper — expose pool state for /api/health or logging. */
export function groqPoolStatus() {
  const now = Date.now();
  return pool.map((k) => ({
    label: k.label,
    requestCount: k.requestCount,
    cooling: k.cooldownUntil > now,
    coolingFor: Math.max(0, Math.round((k.cooldownUntil - now) / 1000)),
    lastError: k.lastError,
  }));
}
