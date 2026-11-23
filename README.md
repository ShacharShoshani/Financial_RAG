# Financial RAG Project

An experimental Retrieval-Augmented Generation (RAG) system for answering questions about public companies' financials.

The project pulls financial data from public sources such as SEC EDGAR, turns it into plain-text documents, and stores them in a vector database (Chroma). To answer a question, it retrieves the most relevant facts from Chroma and passes them to an LLM (Gemini), which answers using only those facts and cites them.

## Status

| Component | Location | State |
|-----------|----------|-------|
| Ingestion worker | [`core/ingestion_worker/`](core/ingestion_worker/) | In progress |
| Backend | [`core/backend/`](core/backend/) | Not started |
| Frontend | [`core/frontend/`](core/frontend/) | Not started |
| Vector store | [`data/chroma_db/`](data/chroma_db/) | In progress |

### Ingestion worker

The ingestion worker is a Python service (managed with [uv](https://docs.astral.sh/uv/)) that currently runs the whole RAG pipeline end to end. [`main.py`](core/ingestion_worker/main.py) runs six stages: fetch documents, tokenize them with spaCy, split them into chunks and embed them with sentence-transformers (`all-MiniLM-L6-v2`), store them in Chroma, retrieve the chunks closest to a sample question (`USER_QUESTION`), and generate an answer with Gemini.

- **`BaseFetcher`** ([`sources/base.py`](core/ingestion_worker/sources/base.py)) is the abstract base for every data source. Each source implements two steps: `_fetch_raw` downloads the raw data, and `_preprocess` converts it into documents.
- **`HistoricalEdgarFetcher`** ([`sources/historical_edgar.py`](core/ingestion_worker/sources/historical_edgar.py)) downloads the SEC EDGAR Company Facts bulk dataset (`companyfacts.zip`) and turns each distinct financial XBRL fact into its own document holding one natural-language sentence that names the company, ticker, value and the exact period it covers.
- **`FinancialDocument`** ([`schemas/document.py`](core/ingestion_worker/schemas/document.py)) is the Pydantic model every fetcher returns: a stable `document_id`, a title, the text content, an optional description, the ticker, document type, publish date, publisher, and source URL.
- **`chunk_tokenized_context`** ([`utils/chunking.py`](core/ingestion_worker/utils/chunking.py)) splits a tokenized document into overlapping chunks. Chunk size is measured in the embedding model's subword tokens.
- **Vector store** ([`stores/chroma.py`](core/ingestion_worker/stores/chroma.py)): `store_embeddings` upserts chunks into Chroma, `fetch_stored_chunk` reads one back, and `query_similar_chunks` returns the chunks nearest to a query embedding, each with its cosine distance.

## Quick start

```bash
cd core/ingestion_worker
uv sync
uv run spacy download en_core_web_sm
cp .env.example .env      # then set SEC_CONTACT_EMAIL and GEMINI_API_KEY
uv run pytest
docker compose -f ../../docker-compose.yml up -d   # starts Chroma (port 8000) and Jaeger for Chroma traces (UI on port 16686)
uv run python main.py     # fetches EDGAR facts for 10 large companies, embeds them, stores them in Chroma, then answers a sample question with Gemini
```

The SEC requires a contact email in the `User-Agent` header of every request, so `SEC_CONTACT_EMAIL` must be set. Without `GEMINI_API_KEY`, the worker still runs every other stage but skips the answer at the end. Chroma sends OpenTelemetry traces to Jaeger, which you can browse at <http://localhost:16686>. See the [ingestion worker setup guide](docs/setup_guides/ingestion_worker.md) for the full instructions.

## Repository layout

```text
.
├── core/
│   ├── ingestion_worker/   # fetching, embedding, storage, retrieval, and answer generation (Python)
│   ├── backend/            # API service (planned)
│   └── frontend/           # user interface (planned)
├── data/
│   └── chroma_db/          # Chroma server data (mounted into the container)
├── docs/                   # project documentation (see index below)
└── docker-compose.yml      # local Chroma server and Jaeger tracing UI
```

## Documentation index

### Setup guides

- [Ingestion Worker: Environment Setup](docs/setup_guides/ingestion_worker.md): installing uv and Python, syncing dependencies, downloading the spaCy model, configuring environment variables, starting Chroma and Jaeger with Docker Compose, viewing Chroma traces, running the worker and tests, managing packages, and configuring VS Code.

### Data sources

- [EDGAR Historical Data: Terminology Guide](docs/edgar_historical_data/README.md): the fields and terms in the SEC Company Facts dataset (CIK, XBRL, taxonomies, units, frames, and form types) and the current limitations of how the project converts facts to sentences.

### Architecture

- [`docs/architecture/`](docs/architecture/): no documents yet.

### API specs

- [`docs/api_specs/`](docs/api_specs/): no documents yet.
