import "dotenv/config";
import express from "express";

import vision from "./api/vision";
import steps from "./api/steps";
import searchSteps from "./api/search-steps";
import parseCommand from "./api/parse-command";
import videoSteps from "./api/video-steps";
import visionStep from "./api/vision-step";
import resolveConflict from "./api/resolve-conflict";
import classifyStop from "./api/classify-stop";
import clipboardAction from "./api/clipboard-action";
import describeImage from "./api/describe-image";
import classifyRenameResponse from "./api/classify-rename-response";
import classifyTutorialContent from "./api/classify-tutorial-content";
import transcribe from "./api/transcribe";
import searchWeb from "./api/search-web";
import matchElement from "./api/match-element";
import describeElements from "./api/describe-elements";
import targetAliases from "./api/target-aliases";

import authSignin from "./api/auth/signin";
import authSignup from "./api/auth/signup";
import authVerifyOtp from "./api/auth/verify-otp";
import authResendOtp from "./api/auth/resend-otp";
import authForgotPassword from "./api/auth/forgot-password";
import authResetPassword from "./api/auth/reset-password";
import authRefresh from "./api/auth/refresh";
import authMe from "./api/auth/me";
import authOauthStart from "./api/auth/oauth-start";
import authOauthCallback from "./api/auth/oauth-callback";

import routinesList from "./api/routines/list";
import routinesUpsert from "./api/routines/upsert";
import routinesDelete from "./api/routines/delete";

import { requireAuth } from "./lib/auth";
import { authRateLimit } from "./lib/auth-ratelimit";

const app = express();

app.set("trust proxy", 1);

app.use(express.json({ limit: "60mb" }));

app.use((_req, res, next) => {
  res.setHeader("Access-Control-Allow-Origin", "*");
  res.setHeader("Access-Control-Allow-Methods", "GET, POST, DELETE, OPTIONS");
  res.setHeader("Access-Control-Allow-Headers", "Content-Type, Authorization");
  if (_req.method === "OPTIONS") return res.status(204).end();
  next();
});

app.get("/", (_req, res) => {
  res.json({ status: "ok", name: "Ruby API", endpoints: ["/api/vision", "/api/steps", "/api/parse-command", "/api/auth/signin", "/api/routines/list"] });
});

app.post("/api/vision", vision as any);
app.post("/api/steps", steps as any);
app.post("/api/search-steps", searchSteps as any);
app.post("/api/parse-command", parseCommand as any);
app.post("/api/video-steps", videoSteps as any);
app.post("/api/vision-step", visionStep as any);
app.post("/api/resolve-conflict", resolveConflict as any);
app.post("/api/classify-stop", classifyStop as any);
app.post("/api/clipboard-action", clipboardAction as any);
app.post("/api/describe-image", describeImage as any);
app.post("/api/classify-rename-response", classifyRenameResponse as any);
app.post("/api/classify-tutorial-content", classifyTutorialContent as any);
app.post("/api/transcribe", transcribe as any);
app.post("/api/search-web", searchWeb as any);
app.post("/api/match-element", matchElement as any);
app.post("/api/describe-elements", describeElements as any);
app.post("/api/target-aliases", targetAliases as any);

app.post("/api/auth/signin", authRateLimit("signin"), authSignin as any);
app.post("/api/auth/signup", authRateLimit("signup"), authSignup as any);
app.post("/api/auth/verify-otp", authRateLimit("verify-otp"), authVerifyOtp as any);
app.post("/api/auth/resend-otp", authRateLimit("resend-otp"), authResendOtp as any);
app.post("/api/auth/forgot-password", authRateLimit("forgot-password"), authForgotPassword as any);
app.post("/api/auth/reset-password", authRateLimit("reset-password"), authResetPassword as any);
app.post("/api/auth/refresh", authRefresh as any);
app.get("/api/auth/oauth/start", authRateLimit("oauth-start"), authOauthStart as any);
app.get("/api/auth/oauth/callback", authOauthCallback as any);

app.get("/api/auth/me", requireAuth as any, authMe as any);

app.get("/api/routines/list", requireAuth as any, routinesList as any);
app.post("/api/routines/upsert", requireAuth as any, routinesUpsert as any);
app.post("/api/routines/delete", requireAuth as any, routinesDelete as any);

const PORT = process.env.PORT || 3000;
app.listen(PORT, () => {
  console.log(`Ruby API running on http://localhost:${PORT}`);
});
