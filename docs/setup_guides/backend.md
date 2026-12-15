# Backend: Environment Setup

This guide covers running the backend API in [`core/web_app/backend/`](../../core/web_app/backend/). The backend is one package (`@financial-rag/backend`) in the npm workspace at [`core/web_app/`](../../core/web_app/).

## Prerequisites

| Tool | Version | Notes |
|------|---------|-------|
| [nvm](https://github.com/nvm-sh/nvm) | recent release | Installs and switches to the Node version pinned in `core/web_app/.nvmrc` |
| Node.js | 26.13.1 | Pinned in `.nvmrc`. `engine-strict` in `.npmrc` makes `npm install` fail on an older Node |
| Chroma with ingested data | — | Start it with `docker compose up -d chroma` from the repository root, then run the [ingestion worker](ingestion_worker.md) at least once so the `financial_chunks` collection exists |

## Setup

Run all commands from the workspace directory:

```bash
cd core/web_app
```

### 1. Select Node and install dependencies

```bash
nvm install    # first time only: installs the version in .nvmrc
nvm use
npm install
```

`npm install` runs at the workspace root and installs every package's dependencies into a single `core/web_app/node_modules/`.

### 2. Configure environment variables

```bash
cp backend/.env.example backend/.env
```

| Variable | Required | Default | Description |
|----------|----------|---------|-------------|
| `GEMINI_API_KEY` | yes | — | Gemini API key |
| `GEMINI_MODEL_NAME` | yes | — | Gemini model that writes the answer, for example `gemini-3.5-flash-lite` |
| `PORT` | no | `3000` | HTTP port |
| `CORS_ORIGINS` | no | none | Comma-separated browser origins allowed to call the API. Non-browser clients such as Thunder Client don't need this |
| `RATE_LIMIT_MAX` | no | `100` | Requests allowed per client IP per 15 minutes on `/api` routes |
| `CHROMA_HOST` / `CHROMA_PORT` | no | `localhost` / `8000` | Chroma server address |
| `CHROMA_COLLECTION` | no | `financial_chunks` | Collection the ingestion worker writes to |
| `RETRIEVAL_TOP_K` | no | `40` | Number of chunks retrieved and passed to Gemini |

### 3. Run the API

```bash
npm run dev:backend    # watch mode with tsx, restarts on file changes
```

On first start, the server downloads the `Xenova/all-MiniLM-L6-v2` embedding model (about 90 MB) into the transformers.js cache. It starts listening only after the model loads.

To run the compiled build instead:

```bash
npm run build
npm start --workspace=@financial-rag/backend
```

Type-check every workspace package with `npm run typecheck`.

## Run with Docker

The `backend` service in the repository's [`docker-compose.yml`](../../docker-compose.yml) builds the API from [`backend/Dockerfile`](../../core/web_app/backend/Dockerfile) and runs it next to Chroma. You don't need Node on the host for this.

1. Create `core/web_app/backend/.env` as in [step 2](#2-configure-environment-variables). Compose reads it at startup; the image never contains it.
2. From the repository root:

   ```bash
   docker compose up -d --build        # build the backend image, start Chroma, Jaeger and the backend
   docker compose logs -f backend      # follow the request log
   ```

The API is then on <http://localhost:3000>, the same as when you run it with npm. Inside the compose network, compose sets `CHROMA_HOST=chroma` and `PORT=3000`, overriding those two `.env` values.

The backend runs from the compiled `dist/` build, not in watch mode. After you change the code, rebuild and restart it:

```bash
docker compose up -d --build backend
```

About the image:

- It's built from `node:26.13.1-slim` (Debian). Alpine won't work, because the ONNX runtime that embeds prompts ships only glibc binaries. Keep the `NODE_VERSION` build argument in step with `.nvmrc`.
- The build downloads the embedding model into the image, so containers start without contacting Hugging Face. That makes the first build take a couple of minutes.
- The container runs as the unprivileged `node` user, has a Docker health check on `GET /health`, and shuts down cleanly on `docker stop`.

If `.env` is missing, the container keeps restarting, and `docker compose logs backend` shows `Missing required environment variable GEMINI_API_KEY`.

## Calling the API

### `POST /api/ask`

In Thunder Client, create a `POST` request to `http://localhost:3000/api/ask` with a JSON body:

```json
{ "prompt": "What was Apple's revenue in fiscal 2025?" }
```

The response holds the answer, the model that wrote it, and the excerpts it could cite, numbered to match the `[n]` citations in the answer:

```json
{
  "answer": "Apple reported revenue of ... [2].",
  "model": "gemini-3.5-flash-lite",
  "sources": [
    {
      "rank": 1,
      "ticker": "AAPL",
      "title": "...",
      "text": "Apple Inc. (AAPL) reported ...",
      "distance": 0.266,
      "sourceUrl": "https://..."
    }
  ]
}
```

A missing, empty or over-2,000-character `prompt` returns `400` with an `{"error": "..."}` body. Every error response uses that shape.

Errors from the services behind the API map to these statuses. The server log keeps the underlying error; the client sees only the message.

| Status | When |
|--------|------|
| `400` | The `prompt` is missing, empty, too long, or the body isn't valid JSON |
| `429` | This client went over `RATE_LIMIT_MAX` requests in 15 minutes |
| `502` | Gemini rejected the request (bad API key or unknown model name), failed, returned no answer (for example, blocked by safety filters), or couldn't be reached. The Chroma query also returns `502` when it fails |
| `503` | Gemini's quota is used up (for example, the free tier's daily limit), with a `Retry-After` header. Also returned when Chroma is down or the collection doesn't exist yet |
| `504` | Gemini didn't answer within 30 seconds on its last attempt |

Gemini calls that fail with `408`, `429` or `5xx` are retried up to 2 more times with exponential backoff before the error is returned.

### `GET /health`

Returns `{"status": "ok"}` once the server is listening.
