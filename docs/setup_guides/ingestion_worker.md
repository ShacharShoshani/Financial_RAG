# Ingestion Worker: Environment Setup

This guide covers setting up a local development environment for the ingestion worker in [`core/ingestion_worker/`](../../core/ingestion_worker/).

## Prerequisites

| Tool | Version | Notes |
|------|---------|-------|
| [uv](https://docs.astral.sh/uv/) | recent release | Manages the Python version, virtual environment, and dependencies |
| Python | 3.15.2 | Pinned in `.python-version`. uv installs it for you if it's missing |
| [Docker](https://docs.docker.com/get-docker/) with Docker Compose | recent release | Runs the Chroma vector database server and the Jaeger tracing UI |

### Install uv

macOS / Linux:

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
```

Or with Homebrew:

```bash
brew install uv
```

Check the install:

```bash
uv --version
```

## Setup

Run all commands from the ingestion worker directory:

```bash
cd core/ingestion_worker
```

### 1. Install Python and dependencies

```bash
uv sync
```

This command:

- installs Python 3.15.2 if you don't have it (from `.python-version`)
- creates a virtual environment in `core/ingestion_worker/.venv/`
- installs the exact dependency versions locked in `uv.lock`

### 2. Download the spaCy language model

```bash
uv run spacy download en_core_web_sm
```

This downloads spaCy's small English pipeline (`en_core_web_sm`) into the virtual environment. It isn't installed by `uv sync`, so run this again whenever you recreate `.venv`.

### 3. Configure environment variables

Copy the example file and fill in the values:

```bash
cp .env.example .env
```

| Variable | Required | Purpose |
|----------|----------|---------|
| `APP_NAME` | no | Application name sent in the SEC `User-Agent` header. Defaults to `DefaultRAGProject/1.0` |
| `SEC_CONTACT_EMAIL` | yes | Contact email sent in the SEC `User-Agent` header. The SEC requires one on every request, and `main.py` exits if it's missing |
| `CHROMA_HOST` | no | Host of the Chroma server. Defaults to `localhost` |
| `CHROMA_PORT` | no | Port of the Chroma server. Defaults to `8000` |
| `CHROMA_COLLECTION` | no | Collection that stores the embedded chunks. Defaults to `financial_chunks` |
| `HF_TOKEN` | no | Hugging Face token used to download the embedding model. Without it, downloads work but are rate-limited |
| `GEMINI_API_KEY` | for the answer stage | Gemini API key used to generate the final answer. If it's missing or invalid, the worker skips the answer and still finishes the other stages |
| `GEMINI_MODEL_NAME` | no | Gemini model used to generate the answer. Defaults to `gemini-3.5-flash-lite` |

`.env` is gitignored, so your values stay local.

### 4. Start the Chroma server

The worker writes embeddings to a [Chroma](https://docs.trychroma.com/) server over HTTP. The repository's [`docker-compose.yml`](../../docker-compose.yml) starts two containers:

| Service | Image | Port | Purpose |
|---------|-------|------|---------|
| `chroma` | `chromadb/chroma:1.5.9` | `8000` | The Chroma server. Its data is stored in the repository's `data/chroma_db/` folder |
| `jaeger` | `jaegertracing/jaeger:2.5.0` | `16686` (UI), `4317` (OTLP gRPC) | Receives Chroma's OpenTelemetry traces and shows them in a web UI |
| `backend` | built from `core/web_app/backend/Dockerfile` | `3000` | The backend API. The worker doesn't need it; see the [backend setup guide](backend.md#run-with-docker) |

Start Chroma from the ingestion worker directory (the `-f` flag points at the file in the repository root). Naming the `chroma` service starts Jaeger with it, and skips building the backend image:

```bash
docker compose -f ../../docker-compose.yml up -d chroma
```

Check that Chroma is up:

```bash
curl localhost:8000/api/v2/heartbeat
```

The data persists in `data/chroma_db/` after the containers stop or are removed. Common commands:

```bash
docker compose -f ../../docker-compose.yml stop     # stop the containers
docker compose -f ../../docker-compose.yml start    # start them again
docker compose -f ../../docker-compose.yml down     # stop and remove the containers (data is kept)
docker compose -f ../../docker-compose.yml logs -f chroma   # follow Chroma's logs
```

#### Viewing Chroma telemetry

Chroma has OpenTelemetry tracing built in. The compose file turns it on with two environment variables, `CHROMA_OPEN_TELEMETRY__ENDPOINT` (set to Jaeger's OTLP gRPC port, `http://jaeger:4317`) and `CHROMA_OPEN_TELEMETRY__SERVICE_NAME` (set to `chroma`).

To see the traces:

1. Run the worker (or any other Chroma request) so there is something to trace.
2. Open the Jaeger UI at <http://localhost:16686>.
3. Select the `chroma` service and click **Find Traces**. Each trace shows one request, such as an upsert or a query, with the time spent in each step.

Don't set `RUST_LOG` on the `chroma` service. Chroma applies it to traces as well as to logs, and at `info` level it exports no request traces at all.

Chroma also exports OpenTelemetry metrics, which Jaeger doesn't accept. Its logs therefore show an error about once a minute, ending in `unknown service opentelemetry.proto.collector.metrics.v1.MetricsService`. This is harmless: traces are still exported.

The worker uses the HTTP-only `chromadb-client` package instead of the full `chromadb` package, which can't run in-process on Python 3.15: it depends on `onnxruntime`, which has no Python 3.15 wheels yet.

### 5. Verify the setup

```bash
uv run python --version   # Python 3.15.2
uv run pytest             # all tests should pass (they don't need the Chroma server)
```

## Running the worker

```bash
uv run python main.py
```

The Chroma server must be running (see [Start the Chroma server](#4-start-the-chroma-server)). The worker prints its progress as six numbered stages:

1. **Fetch documents**: downloads the historical EDGAR facts for the companies in `TARGET_COMPANIES`. If a company fails, the worker skips it and continues.
2. **Tokenize**: tokenizes each document with spaCy.
3. **Chunk and embed**: splits the documents into overlapping chunks and embeds them with sentence-transformers (`all-MiniLM-L6-v2`).
4. **Store in vector store**: upserts the chunks into Chroma, then reads one back as a check.
5. **Retrieve**: embeds `USER_QUESTION` with the same model and fetches the `RETRIEVAL_TOP_K` (5) nearest chunks, with their cosine distances.
6. **Generate answer**: sends the retrieved chunks to Gemini as numbered excerpts and asks for an answer based only on them, with citations like `[1]`. Rate-limit and server errors (429, 5xx) are retried up to 5 times with exponential backoff. If generation still fails, the worker prints a warning and exits normally, keeping the output of the earlier stages.

To ask a different question, change `USER_QUESTION` in `main.py`.

Each chunk's ID is derived from its document and position, so running the worker again overwrites existing chunks instead of duplicating them.

On the first run, the worker downloads the SEC Company Facts bulk dataset (about 1 GB compressed) and extracts it into `.data/sec_historical/`. Later runs reuse the extracted files and skip the download. To download a fresh copy, delete `.data/sec_historical/`.

## Day-to-day usage

`uv run` executes a command inside the project's virtual environment, so you don't need to activate it first:

```bash
uv run pytest                     # run the test suite
uv run pytest tests/test_document.py -v   # run one test file
uv run python                     # interactive shell with project deps
```

If you'd rather activate the environment yourself (for example, so your editor or shell picks it up):

```bash
source .venv/bin/activate
pytest
deactivate
```

### Managing dependencies

Use uv instead of `pip` so that `pyproject.toml` and `uv.lock` stay in sync:

```bash
uv add <package>          # add a runtime dependency
uv add --dev <package>    # add a development-only dependency
uv remove <package>       # remove a dependency
uv lock --upgrade         # upgrade locked versions within the constraints
```

Commit both `pyproject.toml` and `uv.lock` after changing dependencies.

## Project layout

```
core/ingestion_worker/
├── .python-version     # pinned Python version
├── .env.example        # template for .env (copy it and fill in your values)
├── .data/              # downloaded datasets (gitignored)
├── main.py             # entry point: runs the pipeline from fetching to answer generation
├── pyproject.toml      # project metadata and dependencies
├── uv.lock             # locked dependency versions (commit this)
├── schemas/            # Pydantic models (e.g. FinancialDocument)
├── sources/            # data source connectors
├── stores/             # vector database persistence (Chroma)
├── utils/              # helpers such as chunking
└── tests/              # pytest test suite
```

## Editor setup (VS Code)

Point the Python extension at the project interpreter:

1. Open the Command Palette (`Cmd+Shift+P`).
2. Run **Python: Select Interpreter**.
3. Choose `core/ingestion_worker/.venv/bin/python`.

## Troubleshooting

**`uv: command not found`**: The uv install directory (usually `~/.local/bin`) is not on your `PATH`. Restart your shell, or add it to `PATH` in `~/.zshrc`.

**`OSError: [E050] Can't find model 'en_core_web_sm'`**: The spaCy model isn't installed in the current virtual environment. Run `uv run spacy download en_core_web_sm`.

**`❌ SEC_CONTACT_EMAIL is missing from the .env file.`**: Create `.env` from `.env.example` and set `SEC_CONTACT_EMAIL`. See [Configure environment variables](#3-configure-environment-variables).

**Connection refused or `Could not connect to a Chroma server`**: The Chroma server isn't running, or `CHROMA_HOST`/`CHROMA_PORT` point somewhere else. Run `docker compose -f ../../docker-compose.yml up -d chroma`, or see [Start the Chroma server](#4-start-the-chroma-server).

**`Conflict. The container name "/chroma" is already in use`**: A `chroma` container from an earlier `docker run` still exists. Remove it with `docker rm -f chroma` (the data in `data/chroma_db/` is kept), then run `docker compose -f ../../docker-compose.yml up -d` again.

**No `chroma` service in the Jaeger UI**: Jaeger only lists a service after it receives a trace from it. Send a request to Chroma (for example, run the worker) and refresh the page. If it still doesn't appear, make sure `RUST_LOG` isn't set on the `chroma` service (see [Viewing Chroma telemetry](#viewing-chroma-telemetry)), then check `docker compose -f ../../docker-compose.yml logs chroma` for trace export errors. The metrics export errors are expected and can be ignored.

**`⚠️ Generation skipped: ...`**: The Gemini call failed after all retries. Check that `GEMINI_API_KEY` is set and valid, and that `GEMINI_MODEL_NAME` names a model your key can access. The earlier stages' output isn't affected.

**Dependencies seem out of date after a pull**: Run `uv sync` again to match `uv.lock`.

**Starting with a clean environment**: Delete the virtual environment and sync again:

```bash
rm -rf .venv
uv sync
uv run spacy download en_core_web_sm
```
