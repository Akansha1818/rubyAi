import type { VercelRequest, VercelResponse } from "@vercel/node";
import { tavilySearch, tavilyHasKeys } from "../lib/tavily";
import { validateRequest } from "../lib/validate";

/**
 * POST /api/search-web
 *
 * Tavily-backed web search for docs fallback. Called by the desktop client
 * when the planner's first attempt fails — we search the user's task
 * against the app's docs and feed the results back into the planner.
 *
 * Request body:
 *   {
 *     query: string,              // "how to change privacy settings on LinkedIn"
 *     max_results?: number,       // default 3
 *     include_domains?: string[], // optional domain filter (e.g. ["linkedin.com"])
 *   }
 *
 * Response:
 *   { answer: string, sources: [{url, title, content, score}] }
 *
 * On any error (no keys, all keys exhausted, network) returns empty results
 * so the caller can fall back gracefully.
 */
export default async function handler(req: VercelRequest, res: VercelResponse) {
  if (!validateRequest(req, res, ["query"])) return;

  const { query, max_results, include_domains } = req.body as {
    query: string;
    max_results?: number;
    include_domains?: string[];
  };

  if (!tavilyHasKeys()) {
    return res.status(200).json({
      answer: "",
      sources: [],
      error: "No Tavily keys configured",
    });
  }

  try {
    const result = await tavilySearch({
      query: String(query).slice(0, 400),
      max_results: Math.min(Math.max(Number(max_results) || 3, 1), 8),
      include_domains: Array.isArray(include_domains) ? include_domains.slice(0, 5) : undefined,
      search_depth: "basic",
      include_answer: true,
    });

    return res.status(200).json({
      answer: result.answer,
      sources: result.sources,
    });
  } catch (error: unknown) {
    const message = error instanceof Error ? error.message : "Unknown error";
    console.error("search-web error:", message);
    return res.status(200).json({ answer: "", sources: [], error: message });
  }
}
