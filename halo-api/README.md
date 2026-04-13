# Halo API — Backend Proxy

Backend proxy between the Halo desktop app and Groq API. Deployed on Vercel.

## Endpoints

| Method | Path | Description |
|--------|------|-------------|
| POST | `/api/vision` | Screenshot → UI element detection via Groq Vision |
| POST | `/api/steps` | Generate step-by-step UI guidance |
| POST | `/api/parse-command` | Parse voice transcript into structured intent |

## Setup

```bash
cd halo-api
npm install
```

## Environment Variables

Set these in Vercel dashboard (Settings → Environment Variables):

| Variable | Description |
|----------|-------------|
| `GROQ_API_KEY` | Your Groq API key (get one at console.groq.com) |
| `ALLOWED_ORIGINS` | Comma-separated allowed CORS origins (optional) |

## Local Development

```bash
# Create .env file
echo "GROQ_API_KEY=your_key_here" > .env

# Run locally
npx vercel dev
```

## Deploy to Vercel

```bash
# First time
npx vercel

# Production deploy
npx vercel --prod
```

Or push to GitHub and connect the repo in the Vercel dashboard for auto-deploys.

## Rate Limiting

30 requests/minute per IP (in-memory). Protects Groq free tier from abuse.
