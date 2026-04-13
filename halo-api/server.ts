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

const app = express();
app.use(express.json({ limit: "3mb" }));

app.use((_req, res, next) => {
  res.setHeader("Access-Control-Allow-Origin", "*");
  res.setHeader("Access-Control-Allow-Methods", "POST, OPTIONS");
  res.setHeader("Access-Control-Allow-Headers", "Content-Type");
  if (_req.method === "OPTIONS") return res.status(204).end();
  next();
});

app.get("/", (_req, res) => {
  res.json({ status: "ok", name: "Halo API", endpoints: ["/api/vision", "/api/steps", "/api/parse-command"] });
});

app.post("/api/vision", vision as any);
app.post("/api/steps", steps as any);
app.post("/api/search-steps", searchSteps as any);
app.post("/api/parse-command", parseCommand as any);
app.post("/api/video-steps", videoSteps as any);
app.post("/api/vision-step", visionStep as any);
app.post("/api/resolve-conflict", resolveConflict as any);
app.post("/api/classify-stop", classifyStop as any);

const PORT = process.env.PORT || 3000;
app.listen(PORT, () => {
  console.log(`Halo API running on http://localhost:${PORT}`);
});
