# Architecture

How the parts of the system fit together, what data passes between them, and why they are built this way. To install and run them, see the [setup guides](../setup_guides/). For the HTTP API, see the [API spec](../api_specs/README.md).

## Overview

The system has two halves that meet only in Chroma. The **ingestion worker** runs on demand and writes facts. The **web app** runs continuously and only reads them.

```mermaid
flowchart LR
    SEC["SEC EDGAR"]
    Gemini["Gemini API"]

    subgraph ingestion["Ingestion (Python, run on demand)"]
        Worker["Ingestion worker"]
        Manifest[("Manifest<br/>SQLite")]
    end

    subgraph web["Web app (TypeScript)"]
        Frontend["Frontend<br/>React, nginx"]
        Backend["Backend<br/>Express"]
    end

    Chroma[("Chroma<br/>facts and catalog")]
    Jaeger["Jaeger"]

    SEC -->|"Company Facts, ticker list"| Worker
    Worker <--> Manifest
    Worker -->|"writes"| Chroma
    Frontend -->|"/api"| Backend
    Backend -->|"reads"| Chroma
    SEC -->|"ticker list"| Backend
    Backend -->|"split question, write answer"| Gemini
    Chroma -->|"traces"| Jaeger
```

The worker also queries Chroma and calls Gemini at the end of a run, to answer one sample question as an end-to-end check. The diagram leaves that out.

| Component | Code | Responsibility |
|---|---|---|
| Ingestion worker | [`core/ingestion_worker/`](../../core/ingestion_worker/) | Turns EDGAR facts into sentences, embeds them and stores them |
| Backend | [`core/web_app/backend/`](../../core/web_app/backend/) | Finds the facts a question needs and has Gemini answer from them |
| Frontend | [`core/web_app/frontend/`](../../core/web_app/frontend/) | Chat page and data sources page. Keeps the conversation in the browser's `localStorage` |
| Chroma | [`docker-compose.yml`](../../docker-compose.yml) | Stores vectors, text and metadata, in `data/chroma_db/` |
| Jaeger | [`docker-compose.yml`](../../docker-compose.yml) | Shows Chroma's request traces |

## Ingestion flow

[`main.py`](../../core/ingestion_worker/main.py) takes one company at a time through every step before starting the next, so memory use doesn't grow with the number of companies.

```mermaid
flowchart TD
    A["Prepare dataset<br/>download and extract companyfacts.zip, or reuse it"] --> B["Select companies<br/>that have a ticker and a facts file"]
    B --> C["Fetch and parse<br/>one sentence per fact in the lookback window"]
    C --> D["Tokenize and chunk<br/>within the embedding model's input limit"]
    D --> E{"Already stored<br/>unchanged?"}
    E -->|"yes"| H["Update catalog"]
    E -->|"no"| F["Embed<br/>all-MiniLM-L6-v2"]
    F --> G["Upsert into Chroma,<br/>then record in manifest"]
    G --> H
    H -->|"next company"| C
```

- **Facts become sentences.** For example: "Apple Inc. (AAPL) reported Revenues of 391,035,000,000 USD for the fiscal year from 2023-10-01 to 2024-09-28." Only the `us-gaap` and `ifrs-full` taxonomies are used. When several filings report the same period, the latest one wins.
- **The lookback window goes by filing date**, not by the period a fact covers. By default it is the current calendar quarter and the one before it.
- **A company that fails is skipped.** The run continues and lists it in the summary.
- **Facts that leave the window stay stored** unless `PRUNE_STALE_CHUNKS=true`.

A new data source is a [`BaseFetcher`](../../core/ingestion_worker/sources/base.py) subclass that returns `FinancialDocument`s. The chunking, embedding and storage code works on those documents, whatever their source. `main.py` currently creates the EDGAR fetcher directly, so it needs a change to run a second one. In Claude Code, `/add-data-source <document type> <documentation URL>` checks whether a source fits this format and proposes a plan to approve before any code is written.

## Question flow

[`RagService`](../../core/web_app/backend/src/services/rag.ts) handles each `POST /api/ask`:

```mermaid
sequenceDiagram
    participant F as Frontend
    participant B as Backend
    participant G as Gemini
    participant C as Chroma

    F->>B: POST /api/ask (prompt, optional tickers)
    B->>B: Match company names and tickers
    opt No match, and no tickers given
        B->>G: Which companies does this name?
        G-->>B: Tickers, checked against SEC's list
    end
    B->>G: Split into searches by company, metric and period
    G-->>B: Searches (JSON)
    loop Each search, in parallel
        B->>B: Embed the search
        B->>C: Nearest chunks, filtered by ticker
        C-->>B: Chunks and distances
    end
    B->>B: Merge, remove duplicates, cap at RETRIEVAL_TOP_K
    B->>G: Answer from these excerpts only
    G-->>B: Answer with [n] citations
    B-->>F: Answer, sources, companies
```

A question normally costs two Gemini requests, or three when matching finds no company. If the named companies have no stored facts, the backend says so and skips the final request.

The first two Gemini steps are optional improvements, so their failure doesn't fail the question:

| Failure | Result |
|---|---|
| SEC's ticker list hasn't loaded | Detection finds nothing, so every company is searched |
| Gemini can't identify the companies | Every company is searched |
| Gemini can't split the question | The whole question is used as one search per company |
| Chroma fails, or Gemini can't write the answer | The request fails with an [error status](../api_specs/README.md#errors) |

The backend guide explains [company detection](../setup_guides/backend.md#company-detection) and [question splitting](../setup_guides/backend.md#question-splitting) in detail.

## Stored data

The names below assume the default `CHROMA_COLLECTION`, `financial_chunks`.

| Store | Holds | Written by | Read by |
|---|---|---|---|
| Chroma `financial_chunks` | One record per chunk: 384-dimension vector, text and metadata. Cosine distance | Worker | Worker, backend |
| Chroma `financial_chunks_catalog` | One record per source, and one per company with its record count and filing dates | Worker | Worker, backend (`GET /api/sources`) |
| Manifest, `core/ingestion_worker/.data/manifests/<collection id>.sqlite3` | A fingerprint of every stored chunk | Worker | Worker |
| Browser `localStorage` | The conversation | Frontend | Frontend |

A chunk's ID is a hash of its document ID and its position in the document. The document ID is made of the ticker, taxonomy, concept, unit and period. It leaves out the filing, so a restated value replaces the old one instead of adding a second.

Each chunk's metadata:

| Field | Meaning |
|---|---|
| `ticker_symbol` | The company's first ticker on SEC's list. Searches filter on it |
| `title`, `description` | The fact's label and period, and the XBRL concept's description |
| `document_id`, `document_type` | The source document's ID, and its kind (`historical_company_facts`) |
| `publisher`, `source_url` | Where the fact came from |
| `publish_ts` | Filing date as a Unix timestamp, from when the value was last stored |
| `chunk_index`, `token_start`, `token_end` | The chunk's position in its document |

## Contracts between the worker and the backend

The two services share no code, so nothing fails at build time if these drift apart. Change both sides together:

| Contract | Worker | Backend |
|---|---|---|
| Embedding model and pooling | `EMBEDDING_MODEL_NAME` in `main.py` | `services/embedder.ts` |
| Collection name | `CHROMA_COLLECTION` | `CHROMA_COLLECTION` |
| Catalog name and fields | `stores/catalog.py`, `schemas/catalog.py` | `services/catalog.ts` |
| Metadata field names | `stores/chroma.py` | `services/vectorStore.ts`, `services/rag.ts` |
| Sentence wording | `sources/historical_edgar.py` | `services/questionSearches.ts`, which words searches the same way |

## Design decisions

| Decision | Why | Cost |
|---|---|---|
| One sentence per fact | Each fact can be retrieved and cited on its own | Millions of small records, and no narrative text to explain the numbers |
| Filter searches by company | Otherwise similar facts from thousands of other companies crowd out the right one | Depends on detecting the company correctly. The UI lets users change it |
| Split questions by metric | One vector for five metrics matches none of them well | One more Gemini request per question |
| Embed locally with a small model | No cost per call, and the same model runs in Python and Node | Changing the model means embedding everything again |
| Keep a manifest outside Chroma | Repeat runs skip embedding and storing unchanged facts | A machine without the manifest file does the full work again |
| Serve the UI and API from one origin | The browser needs no CORS setup | nginx and the Vite dev server must both forward `/api` |

## Deployment

Docker Compose runs everything except the worker, which runs on the host with uv.

| Service | Port | Notes |
|---|---|---|
| Frontend | 8080 | nginx serves the UI and forwards `/api/` to the backend |
| Backend | 3000 | Loads the embedding model before it starts listening |
| Chroma | 8000 | Data in `data/chroma_db/` survives `docker compose down` |
| Jaeger | 16686 (UI), 4317 (traces) | |

## Known limitations

- **Local use only.** Neither the API nor Chroma has authentication or TLS, and Compose publishes both ports.
- **Docker users share one rate limit.** nginx doesn't pass on the client's address, and the backend doesn't trust a proxy, so all requests through port 8080 count as one client.
- **Numbers only.** The system can report what revenue was, but not why it changed.
- **Citations link to the bulk dataset**, not to the individual filing.

[TODO.md](../../TODO.md) lists the planned work, including hosted storage (compared in [Vector storage options](../vector_storage_options/README.md)) and narrative text from filings.
