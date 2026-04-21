// Rotating-key Tavily client.
//
// Tavily (https://tavily.com) is a search API designed for LLM agents:
// returns pre-cleaned web content that's ready to feed into a model. Used
// by Halo as a fallback when the planner fails — we search the user's task
// against app docs and feed the result back into the planner prompt.
//
// Supports up to 10 Tavily API keys:
//   TAVILY_API_KEY     (legacy / fallback)
//   TAVILY_API_KEY_1, TAVILY_API_KEY_2, ..., TAVILY_API_KEY_10
//
// Each free-tier Tavily key gets 1,000 searches/month. Ten keys = 10,000
// searches/month total. On 429/quota errors, the key cools down for 60s
// and the next key in rotation is tried.

const MAX_KEYS = 10;
const COOLDOWN_MS = 60_000;
const TAVILY_ENDPOINT = "https://api.tavily.com/search";

interface KeyEntry {
  key: string;
  label: string;
  cooldownUntil: number;
  requestCount: number;
  lastError: string | null;
}

function loadKeys(): KeyEntry[] {
  const keys: KeyEntry[] = [];

  const primary = process.env.TAVILY_API_KEY;
  if (primary && primary.length > 8) {
    keys.push({
      key: primary,
      label: "TAVILY_API_KEY",
      cooldownUntil: 0,
      requestCount: 0,
      lastError: null,
    });
  }

  for (let i = 1; i <= MAX_KEYS; i++) {
    const envName = `TAVILY_API_KEY_${i}`;
    const value = process.env[envName];
    if (value && value.length > 8) {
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
    console.warn("[tavily] No Tavily API keys configured. /api/search-web will return empty.");
  } else {
    console.log(`[tavily] Loaded ${keys.length} API key(s)`);
  }
  return keys;
}

const pool = loadKeys();
let rotationIndex = 0;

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
  console.warn(`[tavily] key ${entry.label} cooling down: ${error.slice(0, 120)}`);
}

function isRetryable(err: unknown, status: number | null): boolean {
  if (status === 429 || status === 503 || status === 502 || status === 504) return true;
  const msg = err instanceof Error ? err.message : String(err || "");
  return /\b(429|rate.?limit|quota|exhausted|UNAVAILABLE|overloaded|temporarily|timeout|ECONNRESET)\b/i.test(
    msg
  );
}

export interface TavilySearchOptions {
  query: string;
  search_depth?: "basic" | "advanced";
  max_results?: number;
  include_domains?: string[];
  include_answer?: boolean;
}

export interface TavilyResult {
  answer: string;
  sources: Array<{
    url: string;
    title: string;
    content: string;
    score: number;
  }>;
}

export async function tavilySearch(opts: TavilySearchOptions): Promise<TavilyResult> {
  if (pool.length === 0) {
    return { answer: "", sources: [] };
  }

  const body = {
    query: opts.query,
    search_depth: opts.search_depth || "basic",
    max_results: opts.max_results || 3,
    include_answer: opts.include_answer !== false, // default true
    include_raw_content: false,
    include_images: false,
    ...(opts.include_domains && opts.include_domains.length > 0
      ? { include_domains: opts.include_domains }
      : {}),
  };

  let lastErr: unknown = null;
  for (let attempt = 0; attempt < pool.length; attempt++) {
    const idx = pickKeyIndex();
    if (idx === -1) {
      throw lastErr || new Error("All Tavily keys are cooling down");
    }
    const entry = pool[idx];

    try {
      const resp = await fetch(TAVILY_ENDPOINT, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Authorization: `Bearer ${entry.key}`,
        },
        body: JSON.stringify(body),
        signal: AbortSignal.timeout ? AbortSignal.timeout(8000) : undefined,
      });

      if (!resp.ok) {
        const errText = await resp.text();
        const err = new Error(`Tavily ${resp.status}: ${errText.slice(0, 200)}`);
        if (isRetryable(err, resp.status)) {
          markKeyCooling(idx, err.message);
          lastErr = err;
          continue;
        }
        throw err;
      }

      const data: any = await resp.json();
      entry.requestCount++;
      return {
        answer: String(data.answer || "").trim(),
        sources: Array.isArray(data.results)
          ? data.results.map((r: any) => ({
              url: String(r.url || ""),
              title: String(r.title || ""),
              content: String(r.content || "").slice(0, 2000),
              score: Number(r.score) || 0,
            }))
          : [],
      };
    } catch (err) {
      lastErr = err;
      if (isRetryable(err, null)) {
        markKeyCooling(idx, err instanceof Error ? err.message : String(err));
        continue;
      }
      throw err;
    }
  }

  throw lastErr || new Error("All Tavily keys failed");
}

export function tavilyPoolStatus() {
  const now = Date.now();
  return pool.map((k) => ({
    label: k.label,
    requestCount: k.requestCount,
    cooling: k.cooldownUntil > now,
    coolingFor: Math.max(0, Math.round((k.cooldownUntil - now) / 1000)),
    lastError: k.lastError,
  }));
}

export function tavilyHasKeys(): boolean {
  return pool.length > 0;
}
