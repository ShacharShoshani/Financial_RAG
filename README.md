# Financial RAG Project

An experimental Retrieval-Augmented Generation (RAG) system for answering questions about public companies' financials.

The project pulls financial data from public sources such as SEC EDGAR, turns it into plain-text documents, and stores them in a vector database (Chroma). To answer a question, it retrieves the most relevant facts from Chroma and passes them to an LLM (Gemini), which answers using only those facts and cites them.

## Status

| Component | Location | State |
|-----------|----------|-------|
| Ingestion worker | [`core/ingestion_worker/`](core/ingestion_worker/) | In progress |
| Backend | [`core/web_app/backend/`](core/web_app/backend/) | In progress |
| Frontend | [`core/web_app/frontend/`](core/web_app/frontend/) | In progress |
| Vector store | [`data/chroma_db/`](data/chroma_db/) | In progress |

### Ingestion worker

The ingestion worker is a Python service (managed with [uv](https://docs.astral.sh/uv/)) that currently runs the whole RAG pipeline end to end. [`main.py`](core/ingestion_worker/main.py) runs six stages: fetch documents, tokenize them with spaCy, split them into chunks and embed them with sentence-transformers (`all-MiniLM-L6-v2`), store them in Chroma, retrieve the chunks closest to a sample question (`USER_QUESTION`), and generate an answer with Gemini.

- **`BaseFetcher`** ([`sources/base.py`](core/ingestion_worker/sources/base.py)) is the abstract base for every data source. Each source implements two steps: `_fetch_raw` downloads the raw data, and `_preprocess` converts it into documents.
- **`HistoricalEdgarFetcher`** ([`sources/historical_edgar.py`](core/ingestion_worker/sources/historical_edgar.py)) downloads the SEC EDGAR Company Facts bulk dataset (`companyfacts.zip`) and turns each distinct financial XBRL fact into its own document holding one natural-language sentence that names the company, ticker, value and the exact period it covers.
- **`FinancialDocument`** ([`schemas/document.py`](core/ingestion_worker/schemas/document.py)) is the Pydantic model every fetcher returns: a stable `document_id`, a title, the text content, an optional description, the ticker, document type, publish date, publisher, and source URL.
- **`chunk_tokenized_context`** ([`utils/chunking.py`](core/ingestion_worker/utils/chunking.py)) splits a tokenized document into overlapping chunks. Chunk size is measured in the embedding model's subword tokens.
- **Vector store** ([`stores/chroma.py`](core/ingestion_worker/stores/chroma.py)): `store_embeddings` upserts chunks into Chroma, `fetch_stored_chunk` reads one back, and `query_similar_chunks` returns the chunks nearest to a query embedding, each with its cosine distance.
- **`IngestionManifest`** ([`stores/manifest.py`](core/ingestion_worker/stores/manifest.py)) records which chunks are stored, in a local SQLite file, so a re-run embeds and stores only new or changed ones.
- **Catalog** ([`stores/catalog.py`](core/ingestion_worker/stores/catalog.py)) records each source, and each company's record count and filing dates, in a small Chroma collection of its own. The frontend's data sources page shows it.

### Backend

The backend is an Express 5 API written in TypeScript, in the `@financial-rag/backend` package of the npm workspace in [`core/web_app/`](core/web_app/). `POST /api/ask` takes a user's prompt and answers it with the same retrieve-and-generate flow as the ingestion worker's last two stages: it asks Gemini to split the prompt into one search per company and metric, embeds each search with `all-MiniLM-L6-v2` (the ONNX port run by transformers.js, so the vectors match the stored ones), queries Chroma for the nearest chunks, and asks Gemini to answer from the merged chunks only. When the prompt names companies, by ticker or by name, it searches only their facts, so other companies' facts can't crowd them out. The Gemini model is set by `GEMINI_MODEL_NAME`.

- **`applyBaseMiddleware`** ([`middleware/base.ts`](core/web_app/backend/src/middleware/base.ts)) registers the middleware every route shares: request logging (morgan), security headers (helmet), CORS, a per-IP rate limit on `/api` (express-rate-limit), a 16 KB JSON body limit, and a query parser that keeps one string per parameter.
- **`RagService`** ([`services/rag.ts`](core/web_app/backend/src/services/rag.ts)) runs split → embed → retrieve → merge → generate and returns the answer with its numbered sources and the companies it searched.
- **`CompanyDirectory`** ([`services/companyDirectory.ts`](core/web_app/backend/src/services/companyDirectory.ts)) downloads SEC's ticker list on startup, and **`detectCompanies`** ([`services/companyDetection.ts`](core/web_app/backend/src/services/companyDetection.ts)) matches a prompt's tickers and company names against it. If that finds none, **`extractCompaniesWithLlm`** ([`services/companyExtraction.ts`](core/web_app/backend/src/services/companyExtraction.ts)) asks Gemini for the tickers as schema-checked JSON, which catches short names like "Ford". Set `SEC_CONTACT_EMAIL` in the backend's `.env` to turn this on.
- **`splitIntoSearches`** ([`services/questionSearches.ts`](core/web_app/backend/src/services/questionSearches.ts)) asks Gemini for a question's searches as schema-checked JSON and words them like the stored facts, so a question about several metrics retrieves the facts for each one.
- **`CatalogStore`** ([`services/catalog.ts`](core/web_app/backend/src/services/catalog.ts)) reads the worker's catalog for `GET /api/sources`, which describes the stored sources, companies and filing dates.

### Frontend

The frontend is a React + TypeScript chat page built with Vite, in the `@financial-rag/frontend` package of the same workspace. It sends each prompt to `POST /api/ask` with the Fetch API and shows the answer with its cited sources, and the searched companies as chips that can be removed or added to re-ask the question. Messages are kept in the browser's `localStorage` for now. A second page, **Data sources**, lists the sources, the range of filing dates and the covered companies, with a search box.

- **Messaging module** ([`src/messaging/`](core/web_app/frontend/src/messaging/)) owns all backend calls (`api.ts`) and message storage (`storage.ts`, behind a `MessageStore` interface). The `useChat` hook connects the two to the UI.
- The app calls `/api` on its own origin: the Vite dev server forwards it to the backend in development, and nginx does in Docker, so no CORS setup is needed.

## Quick start

```bash
cd core/ingestion_worker
uv sync
uv run spacy download en_core_web_sm
cp .env.example .env      # then set SEC_CONTACT_EMAIL and GEMINI_API_KEY
uv run pytest
docker compose -f ../../docker-compose.yml up -d chroma   # starts Chroma (port 8000) and Jaeger for Chroma traces (UI on port 16686)
uv run python main.py     # embeds the EDGAR facts filed in the current quarter and the DATA_LOOKBACK_QUARTERS (default 1) before it for every listed company, stores them in Chroma, reports the stored volume, then answers a sample question with Gemini
```

To run the backend once Chroma holds data (it uses Node 26.13.1, pinned in `core/web_app/.nvmrc`):

```bash
cd core/web_app
nvm use
npm install
cp backend/.env.example backend/.env   # then set GEMINI_API_KEY and GEMINI_MODEL_NAME
npm run dev:backend                    # http://localhost:3000, then POST {"prompt": "..."} to /api/ask
```

Start the chat UI in a second terminal with `npm run dev:frontend` (http://localhost:5173).

Or run everything in Docker: create `core/web_app/backend/.env` as above, then run `docker compose up -d --build` from the repository root and open http://localhost:8080.

The SEC requires a contact email in the `User-Agent` header of every request, so `SEC_CONTACT_EMAIL` must be set. Without `GEMINI_API_KEY`, the worker still runs every other stage but skips the answer at the end. Chroma sends OpenTelemetry traces to Jaeger, which you can browse at <http://localhost:16686>. See the [ingestion worker setup guide](docs/setup_guides/ingestion_worker.md) for the full instructions.

## Repository layout

```text
.
├── core/
│   ├── ingestion_worker/   # fetching, embedding, storage, retrieval, and answer generation (Python)
│   └── web_app/            # npm workspace for the web app (TypeScript, Node 26)
│       ├── backend/        # Express API: retrieve from Chroma, answer with Gemini
│       └── frontend/       # React chat UI (Vite), served by nginx in Docker
├── data/
│   └── chroma_db/          # Chroma server data (mounted into the container)
├── docs/                   # project documentation (see index below)
└── docker-compose.yml      # local Chroma server, Jaeger tracing UI, the backend API and the frontend
```

## Documentation index

### Setup guides

- [Ingestion Worker: Environment Setup](docs/setup_guides/ingestion_worker.md): installing uv and Python, syncing dependencies, downloading the spaCy model, configuring environment variables, starting Chroma and Jaeger with Docker Compose, viewing Chroma traces, running the worker and tests, managing packages, and configuring VS Code.

- [Backend: Environment Setup](docs/setup_guides/backend.md): installing Node with nvm, installing the workspace, configuring environment variables, running the API, and calling `POST /api/ask` from Thunder Client.

- [Frontend: Environment Setup](docs/setup_guides/frontend.md): how the messaging module is organised, running the chat UI with the Vite dev server, and running it in Docker behind nginx.

### Data sources

- [EDGAR Historical Data: Terminology Guide](docs/edgar_historical_data/README.md): the fields and terms in the SEC Company Facts dataset (CIK, XBRL, taxonomies, units, frames, and form types) and the current limitations of how the project converts facts to sentences.

### Architecture

- [Architecture](docs/architecture/README.md): how the worker, backend, frontend and Chroma fit together, the ingestion and question flows, the stored data, design decisions and known limitations.

- [Vector Storage Options](docs/vector_storage_options/README.md): hosted databases that could replace the local Chroma server, with their prices, estimated monthly cost for this project, regions in or near Israel, and what is still to be confirmed.

### API specs

- [API spec](docs/api_specs/README.md): the backend's endpoints, errors and rate limit, with a full [OpenAPI description](docs/api_specs/openapi.yaml).
