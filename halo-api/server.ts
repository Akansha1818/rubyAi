import "dotenv/config";
import express from "express";

// Existing endpoints
import vision from "./api/vision";
import steps from "./api/steps";
import searchSteps from "./api/search-steps";
import parseCommand from "./api/parse-command";
import videoSteps from "./api/video-steps";
import visionStep from "./api/vision-step";
import resolveConflict from "./api/resolve-conflict";
import classifyStop from "./api/classify-stop";
import transcribe from "./api/transcribe";
import searchWeb from "./api/search-web";
import matchElement from "./api/match-element";
import describeElements from "./api/describe-elements";

// Auth endpoints
import authSignin from "./api/auth/signin";
import authSignup from "./api/auth/signup";
import authRefresh from "./api/auth/refresh";
import authMe from "./api/auth/me";
import authOauthStart from "./api/auth/oauth-start";
import authOauthCallback from "./api/auth/oauth-callback";

// Routine sync endpoints
import routinesList from "./api/routines/list";
import routinesUpsert from "./api/routines/upsert";
import routinesDelete from "./api/routines/delete";

// Auth middleware
import { requireAuth } from "./lib/auth";

const app = express();
// Audio uploads (base64 wav/mp3) can be 1-5 MB for short commands. Tutorial
// videos compressed to 32kbps opus are ~1 MB/min, base64 adds ~33% overhead.
// A 30-minute tutorial is ~40 MB base64. Cap at 60 MB to give headroom.
app.use(express.json({ limit: "60mb" }));

app.use((_req, res, next) => {
  res.setHeader("Access-Control-Allow-Origin", "*");
  res.setHeader("Access-Control-Allow-Methods", "GET, POST, DELETE, OPTIONS");
  res.setHeader("Access-Control-Allow-Headers", "Content-Type, Authorization");
  if (_req.method === "OPTIONS") return res.status(204).end();
  next();
});

app.get("/", (_req, res) => {
  res.json({ status: "ok", name: "Halo API", endpoints: ["/api/vision", "/api/steps", "/api/parse-command", "/api/auth/signin", "/api/routines/list"] });
});

// ── Existing (no auth required) ──────────────────────────────────
app.post("/api/vision", vision as any);
app.post("/api/steps", steps as any);
app.post("/api/search-steps", searchSteps as any);
app.post("/api/parse-command", parseCommand as any);
app.post("/api/video-steps", videoSteps as any);
app.post("/api/vision-step", visionStep as any);
app.post("/api/resolve-conflict", resolveConflict as any);
app.post("/api/classify-stop", classifyStop as any);
app.post("/api/transcribe", transcribe as any);
app.post("/api/search-web", searchWeb as any);
app.post("/api/match-element", matchElement as any);
app.post("/api/describe-elements", describeElements as any);

// ── Auth (public) ─────────────────────────────────────────────────
app.post("/api/auth/signin", authSignin as any);
app.post("/api/auth/signup", authSignup as any);
app.post("/api/auth/refresh", authRefresh as any);
app.get("/api/auth/oauth/start", authOauthStart as any);
app.get("/api/auth/oauth/callback", authOauthCallback as any);

// ── Auth (protected) ──────────────────────────────────────────────
app.get("/api/auth/me", requireAuth as any, authMe as any);

// ── Routine sync (protected) ─────────────────────────────────────
app.get("/api/routines/list", requireAuth as any, routinesList as any);
app.post("/api/routines/upsert", requireAuth as any, routinesUpsert as any);
app.post("/api/routines/delete", requireAuth as any, routinesDelete as any);

const PORT = process.env.PORT || 3000;
app.listen(PORT, () => {
  console.log(`Halo API running on http://localhost:${PORT}`);
});
