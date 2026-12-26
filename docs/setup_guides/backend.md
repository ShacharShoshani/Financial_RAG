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
| `RETRIEVAL_TOP_K_PER_SEARCH` | no | `10` | Number of chunks retrieved by each of the searches a question is split into (see [Question splitting](#question-splitting)) |
| `RETRIEVAL_TOP_K` | no | `70` | The most chunks passed to Gemini, over all of a question's searches. A question that couldn't be split is searched as a whole with this many chunks, shared equally between the companies it names |
| `SEC_CONTACT_EMAIL` | no | none | Contact email for the `User-Agent` header SEC requires when the backend downloads its company list. Without it, [company detection](#company-detection) is off and every question searches all companies |
| `APP_NAME` | no | `FinancialRAGBackend/1.0` | App name for the same `User-Agent` header |
| `COMPANY_LLM_FALLBACK` | no | `true` | When matching finds no company in a question, ask Gemini for the tickers it names. Costs one extra Gemini request for each such question. `true` or `false` |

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

The backend detects the companies the prompt names and searches only their facts (see [Company detection](#company-detection)). To choose the companies yourself, add `tickers`, a list of up to 10 tickers or company names. It replaces detection, and an empty list searches every company:

```json
{ "prompt": "Compare their operating income", "tickers": ["AAPL", "Microsoft"] }
```

The response holds the answer, the model that wrote it, the excerpts it could cite, numbered to match the `[n]` citations in the answer, and the companies the search was limited to (empty when it searched every company):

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
  ],
  "companies": [{ "ticker": "AAPL", "name": "Apple Inc.", "hasFacts": true }]
}
```

`hasFacts` is `false` for a company with no facts in the collection, for example one whose latest filing is older than the ingestion worker's lookback window. The answer then starts with a note saying so. If none of the companies has facts, the backend returns that note as the answer without calling Gemini.

A missing, empty or over-2,000-character `prompt` returns `400` with an `{"error": "..."}` body. Every error response uses that shape.

Errors from the services behind the API map to these statuses. The server log keeps the underlying error; the client sees only the message.

| Status | When |
|--------|------|
| `400` | The `prompt` is missing, empty, too long, `tickers` isn't a list of up to 10 non-empty strings, or the body isn't valid JSON |
| `429` | This client went over `RATE_LIMIT_MAX` requests in 15 minutes |
| `502` | Gemini rejected the request (bad API key or unknown model name), failed, returned no answer (for example, blocked by safety filters), or couldn't be reached. The Chroma query also returns `502` when it fails |
| `503` | Gemini's quota is used up (for example, the free tier's daily limit), with a `Retry-After` header. Also returned when Chroma is down or the collection doesn't exist yet |
| `504` | Gemini didn't answer within 30 seconds on its last attempt |

Gemini calls that fail with `408`, `429` or `5xx` are retried up to 2 more times with exponential backoff before the error is returned.

### Company detection

With 1.7 million facts in the collection, similarity search alone lets other companies' facts crowd out the company a question is about. So the backend limits the search to the companies the question names, running one search per company.

On startup, the backend downloads SEC's [`company_tickers.json`](https://www.sec.gov/files/company_tickers.json) (under 1 MB) and keeps every company's tickers and name in memory. If the download fails, it retries in the background, waiting 5 seconds and doubling up to 10 minutes. Until the list loads, and whenever `SEC_CONTACT_EMAIL` is unset, questions are answered without a company filter.

A question matches a company by:

- **Ticker**, written in upper case (`AAPL`), or in any case with a `$` prefix (`$aapl`). One-letter tickers (`$F`) and tickers that are also common abbreviations (`$AI`, `$EPS`) need the `$`.
- **Full name**, without suffixes such as Inc., Corp., Co., Holdings and state tags like `\DE\`: "Apple", "Microsoft", "Bank of America", "Johnson & Johnson", "Exxon Mobil". A one-word name such as Apple, Target or Visa is often an everyday word too, so it matches only when capitalized. Partial names don't match: "Goldman" doesn't find Goldman Sachs, and "Ford" doesn't find Ford Motor. Matching first words would cause false matches, such as "Free Cash Flow" for Free Flow USA.

If matching finds no company, the backend asks Gemini, which knows short names, for the tickers the question names. Gemini answers in JSON that follows a schema, `{"tickers": ["F", "GS"]}`, with an empty list when the question names no specific company. The backend keeps only tickers on SEC's list, so an invented ticker can't narrow the search. If that call fails, the question is searched without a filter. This costs one extra Gemini request for every question that matching finds no company in, including general ones such as "Which companies grew fastest?". Set `COMPANY_LLM_FALLBACK=false` to save that request. The fallback is also skipped until SEC's list has loaded.

Up to 5 companies are detected per question, by either method. A company with several tickers (GOOGL, GOOG) is searched under all of them. When detection misses or picks the wrong company, the chat UI lets the user remove a company or add one, which re-asks the question with the `tickers` field.

### Question splitting

A question about five metrics, embedded as one vector, matches none of them strongly, so some of their facts rank too low to be retrieved. The backend therefore asks Gemini to split each question into one search per company, metric and kind of period, as JSON that follows a schema:

```json
{ "searches": [{ "company": "NVDA", "metric": "Research and Development Expense", "period": "quarter" }] }
```

The backend words each search like the stored facts, for example "NVIDIA CORP (NVDA) reported Research and Development Expense for the quarter". That's why Gemini is asked for the metric's XBRL label: a search for "NVIDIA net income for the quarter" ranks other "Income (Loss)" facts above net income itself.

Each search retrieves `RETRIEVAL_TOP_K_PER_SEARCH` chunks of its company. The results are merged without duplicates, and capped at `RETRIEVAL_TOP_K` by taking each search's best chunks in turn, so no metric is crowded out. When a question isn't limited to any company, its searches share `RETRIEVAL_TOP_K` equally instead, because a few chunks are too few to compare companies. At most 30 searches run per question.

This costs one extra Gemini request per question, which counts against the free tier's daily limit. If that request fails, or its result leaves out a company, the backend searches with the whole question instead.

### `GET /api/sources`

Describes the stored data: its sources, the companies it covers and the range of filing dates. The frontend's data sources page shows it.

```json
{
  "sources": [
    { "id": "edgar_company_facts", "name": "SEC EDGAR Company Facts", "url": "https://...", "description": "..." }
  ],
  "companies": [
    {
      "sourceId": "edgar_company_facts",
      "ticker": "AVGO",
      "name": "Broadcom Inc.",
      "records": 558,
      "firstFiled": "2026-12-16",
      "lastFiled": "2026-12-16"
    }
  ],
  "records": 558,
  "firstFiled": "2026-12-16",
  "lastFiled": "2026-12-16"
}
```

`firstFiled` and `lastFiled` are filing dates, not the periods the filings report on. At the top level they cover all companies, and are `null` when nothing is stored.

The data comes from the catalog, a collection the ingestion worker keeps next to the facts, named `CHROMA_COLLECTION` plus `_catalog`. The backend rereads it at most once a minute. If it doesn't exist yet, the endpoint returns `503`: run the ingestion worker once to create it.

### `GET /health`

Returns `{"status": "ok"}` once the server is listening.
