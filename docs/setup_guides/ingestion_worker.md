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
| `CHROMA_DATA_DIR` | no | Chroma's data directory on this machine. The worker measures it to report how much disk the run added. Defaults to the repository's `data/chroma_db/`, the folder `docker-compose.yml` mounts. If the folder doesn't exist (for example, Chroma runs on another host), disk usage isn't reported |
| `DATA_LOOKBACK_QUARTERS` | no | How far back to ingest: the current calendar quarter so far, plus this many full quarters before it. Only facts whose latest filing was filed in this window are stored, for every company with a ticker. Defaults to `1`. Must be a whole number, `0` (the current quarter only) or more |
| `DATA_LOOKBACK_DAYS` | no | The same window in days, for example for a short test run. When set, it overrides `DATA_LOOKBACK_QUARTERS`. Must be a positive whole number. Unset by default |
| `PRUNE_STALE_CHUNKS` | no | Set to `true` to delete chunks an earlier run stored that are no longer in the source or the lookback window. Defaults to `false`. See [Skipping unchanged chunks](#skipping-unchanged-chunks) before turning it on |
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

1. **Select companies**: lists every company that has both a ticker in the SEC's [`company_tickers.json`](https://www.sec.gov/files/company_tickers.json) and a Company Facts file. A company with several share classes (such as GOOGL and GOOG) is ingested once, under its first ticker. Filers without a ticker are skipped.
2. **Ingest**: for one company at a time, reads its facts filed in the lookback window (see `DATA_LOOKBACK_QUARTERS`), tokenizes them with spaCy, splits them into overlapping chunks, embeds the new and changed ones with sentence-transformers (`all-MiniLM-L6-v2`) and upserts them into Chroma. Chunks already stored unchanged are skipped (see [Skipping unchanged chunks](#skipping-unchanged-chunks)). Companies with no facts in the window are skipped, and a company that fails is reported and skipped. Afterwards the worker reads one chunk back as a check.
3. **Storage volume**: reports, in GB and MB, the data written to Chroma (record IDs, float32 vectors, text and metadata) and how much Chroma's data directory grew on disk, which also counts its indexes. See `CHROMA_DATA_DIR`.
4. **Ingestion summary**: reports the data you need to size hardware for larger runs:
   - **Companies**: how many companies were ingested, how many had no facts in the window, how many failed, and the first 10 ingested, with their tickers and CIKs.
   - **Dataset**: whether the bulk dataset was downloaded, extracted or reused this run, the archive size, the download time and average speed, the extraction time, the extracted size and file count, and the total disk the dataset needs. These show the network speed and disk a new machine needs for the first run.
   - **Network**: the network interface the run's internet traffic went through (for example `en0 (Wi-Fi)`), its link speed when the OS reports it (macOS doesn't for Wi-Fi), and the data received and sent through it during ingestion. These two totals count every program on the machine, including the embedding model's download from Hugging Face on a first run. Below them, each download the pipeline made (the dataset archive and the ticker map) is listed with its size, time, average speed and latency, which is the time until the SEC server starts responding. Loopback and Docker interfaces are left out, so traffic to a local Chroma server isn't counted.
   - **Time**: total ingestion time, split by step (downloading and extracting the dataset, loading models, fetching and parsing, tokenizing and chunking, comparing with the manifest, embedding, storing, pruning, measuring disk). The step with the largest share limits speed. Embedding speeds up most with a GPU. Storing depends on the Chroma server's CPU and disk, and fetching on disk reads.
   - **Throughput**: chunks per second overall and for embedding and storing alone. Divide the number of chunks you plan to store by these rates to estimate the run time on this machine.
   - **Machine**: OS, CPU architecture and cores, the embedding device (`cpu`, `mps` or `cuda`) and the worker's peak memory against the machine's total. Peak memory covers only the worker process, not the Chroma container (see `docker stats chroma`).
5. **Retrieve**: embeds `USER_QUESTION` with the same model and fetches the `RETRIEVAL_TOP_K` (70) nearest chunks of the companies in `USER_QUESTION_TICKERS` (Apple's `AAPL`), with their cosine distances. Without that filter, other companies' facts crowd Apple's out of the results.
6. **Generate answer**: if no chunks were retrieved, for example because Apple wasn't ingested, prints a warning and skips this stage. Otherwise it sends the retrieved chunks to Gemini as numbered excerpts and asks for an answer based only on them, with citations like `[1]`. Rate-limit and server errors (429, 5xx) are retried up to 5 times with exponential backoff. If generation still fails, the worker prints a warning and exits normally, keeping the output of the earlier stages.

To ask a different question, change `USER_QUESTION` in `main.py`, and set `USER_QUESTION_TICKERS` to the tickers it names, or to `[]` to search every company.

### Skipping unchanged chunks

Each chunk's ID is derived from its document and position, so running the worker again never duplicates chunks. It also skips the ones already stored, so an interrupted run continues where it stopped, at the first company it hadn't finished.

The worker keeps a list of what it stored, the manifest, in `.data/manifests/`: one SQLite file per Chroma collection, named after the collection's ID. It holds each chunk's ID and a fingerprint, which is a hash of the text, metadata and embedding model name. For each company, the worker compares the source with the manifest:

| Chunk | What the worker does |
|---|---|
| Not in the manifest | Embeds and stores it |
| Fingerprint changed (for example, a restated value) | Embeds it and overwrites the stored one |
| Fingerprint unchanged | Skips it |
| In the manifest, but no longer in the source or the lookback window | Keeps it, or deletes it when `PRUNE_STALE_CHUNKS=true` |

After the last company, the worker prints how many chunks were new, changed, deleted and unchanged, on a line starting with `Records:`. Without `PRUNE_STALE_CHUNKS=true`, nothing is deleted, and it reports how many stale chunks it kept.

Good to know:

- **The first run with a manifest stores everything once**, even if the collection already holds the data, because the manifest starts empty.
- **Pruning follows the current window.** With `PRUNE_STALE_CHUNKS=true`, a short test such as `DATA_LOOKBACK_DAYS=7` deletes nearly everything a longer window stored. It never deletes chunks that aren't in the manifest, such as those stored before the manifest existed, or those of companies the SEC no longer lists.
- **The filing date isn't part of the fingerprint.** A new filing that repeats an earlier figure doesn't cause it to be stored again, so `publish_ts` in Chroma is the filing date from when the value was last stored.
- **A recreated collection starts with an empty manifest**, because it has a new ID. If the collection holds fewer chunks than the manifest lists, the worker checks each company's chunks and stores the missing ones again.
- **To store everything again**, delete the collection's file in `.data/manifests/`.
- **New filings need a fresh dataset.** The worker reuses the extracted SEC files, so a re-run finds nothing new until you download them again (see the end of this section).

### Catalog for the data sources page

As each company is stored, the worker records its name, ticker, number of records and range of filing dates in a second Chroma collection, named `CHROMA_COLLECTION` plus `_catalog`. It also stores each source's name, link and description, which come from the `info` attribute of its fetcher. The frontend's data sources page shows this catalog.

- **To fill it for data you already have**, run the worker once. Unchanged chunks aren't embedded again. Companies whose stored facts are all older than the lookback window aren't added.
- **Without pruning**, a company's date range only widens, because its older records are kept. With `PRUNE_STALE_CHUNKS=true`, it follows the current window, and companies with nothing in it are removed.

The lookback window sets how much data a run stores. It counts calendar quarters by filing date, not the fiscal periods the filings report on. The default is the current quarter so far plus the full quarter before it, so nearly every company that files on schedule has its latest report stored. For example, a run on 2026-12-25 stores facts filed since 2026-07-01. The window grows from about 90 days at the start of a quarter to about 180 at the end, then moves forward one quarter.

For scale, a 100-day window measured in 2026 stored about 1.7 million facts from about 5,000 companies: the run took about two hours and Chroma needed about 4 GB of memory. Expect more than that later in a quarter. A year or more (`DATA_LOOKBACK_QUARTERS=4`) covers several million facts from several thousand companies: embedding them can take hours, and Chroma keeps its search index in memory, so a year's vectors need over 8 GB of memory for the Chroma container. Make sure Docker allows the container that much memory before you ingest a long window. Watch `docker stats chroma` during a run to see how much memory your window needs. To check your setup quickly, use a shorter window, such as `DATA_LOOKBACK_DAYS=7`.

On the first run, the worker downloads the SEC Company Facts bulk dataset (about 1 GB compressed) and extracts it into `.data/sec_historical/`, along with the SEC ticker map (`company_tickers.json`). Both steps show a progress bar. The download is written to `companyfacts.zip.part` and extraction to `companyfacts.partial/`, each renamed only once complete, so an interrupted run is redone cleanly the next time. Later runs reuse the extracted files and skip the download. To download a fresh copy, delete `.data/sec_historical/`.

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
├── .data/              # downloaded datasets and ingestion manifests (gitignored)
├── main.py             # entry point: runs the pipeline from fetching to answer generation
├── pyproject.toml      # project metadata and dependencies
├── uv.lock             # locked dependency versions (commit this)
├── schemas/            # Pydantic models (e.g. FinancialDocument)
├── sources/            # data source connectors
├── stores/             # vector database persistence (Chroma) and the ingestion manifest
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
