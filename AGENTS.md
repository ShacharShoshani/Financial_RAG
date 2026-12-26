# AGENTS.md

Instructions for AI coding agents working in this repository. This is the single source of truth: `CLAUDE.md` imports it. Human-facing docs live in [README.md](README.md) and [docs/](docs/).

## Project overview

An experimental Retrieval-Augmented Generation (RAG) system that answers questions about public companies' financials. It turns SEC EDGAR Company Facts into one-sentence documents, embeds them with `all-MiniLM-L6-v2`, stores them in Chroma, and answers questions with Gemini using only the retrieved facts, with `[n]` citations.

- **Ingestion worker:** Python 3.15.2, managed with uv. It uses Pydantic, spaCy, sentence-transformers, `chromadb-client` (HTTP only) and `google-genai`, and is tested with pytest.
- **Web app:** an npm workspace on Node 26.13.1 (`engine-strict`) in TypeScript (strict, `nodenext`). The backend is Express 5 with transformers.js, `chromadb` and `@google/genai`. The frontend is React 19 built with Vite and served by nginx in Docker.
- **Infrastructure:** `docker-compose.yml` runs Chroma (port 8000), Jaeger (16686), the backend (3000) and the frontend (8080).

## Repository layout

| Path | Responsibility |
|------|----------------|
| `core/ingestion_worker/` | Python pipeline: fetch → tokenize → chunk/embed → store → retrieve → answer (`main.py`) |
| `core/ingestion_worker/sources/` | Data-source fetchers. Subclass `BaseFetcher` and implement `_fetch_raw` and `_preprocess` |
| `core/ingestion_worker/schemas/` | Pydantic models (`FinancialDocument`, chunk and context types) |
| `core/ingestion_worker/stores/` | Chroma persistence and similarity queries |
| `core/ingestion_worker/utils/` | Helpers such as token-based chunking |
| `core/ingestion_worker/tests/` | pytest suite. It must not need a running Chroma server or network access |
| `core/web_app/backend/src/` | Express API: `routes/`, `middleware/`, `services/` (embedder, vectorStore, llm, rag), `config.ts` |
| `core/web_app/frontend/src/` | React chat UI. Only `messaging/` talks to the backend or storage, and components import from `messaging/index.ts` |
| `data/chroma_db/` | Chroma server data, mounted into the container. Gitignored except `.gitkeep` |
| `docs/` | Setup guides, the EDGAR terminology guide, the architecture overview, and the API spec (`api_specs/openapi.yaml`, updated by hand when a route changes) |

## Commands

**Ingestion worker.** Run these from `core/ingestion_worker/`:

```bash
uv sync                                  # install Python 3.15.2 + locked deps into .venv
uv run spacy download en_core_web_sm     # spaCy model (not installed by uv sync)
uv run pytest                            # run all tests
uv run pytest tests/test_chunking.py -v  # run one test file
uv run ruff format .                     # format Python (config: [tool.ruff] in pyproject.toml)
uv run ruff format --check .             # check formatting without writing
uv run python main.py                    # full pipeline (needs Chroma, network, .env)
uv add <pkg> / uv add --dev <pkg>        # manage deps; never use pip
```

**Web app.** Run these from `core/web_app/`, on Node 26.13.1 (`nvm use`):

```bash
npm install                 # install every workspace package
npm run dev:backend         # API on http://localhost:3000 (tsx watch)
npm run dev:frontend        # UI on http://localhost:5173 (Vite, proxies /api)
npm run typecheck           # type-check all packages (the main web app check)
npm run build               # build all packages
npm run format              # format with Prettier (config: .prettierrc.json)
npm run format:check        # check formatting without writing
```

**Infrastructure.** Run these from the repo root:

```bash
docker compose up -d chroma            # Chroma + Jaeger only
docker compose up -d --build           # everything
docker compose up -d --build backend   # rebuild one service after code changes
```

**Formatting:** Python uses Ruff's formatter and the web app uses Prettier, both at 100 columns with double quotes. Run the matching format command on files you change. No linter is configured yet: don't add one unless the user asks.

## Coding conventions

- **Python:** type hints everywhere, Pydantic models for data that crosses stages, and new data sources as `BaseFetcher` subclasses. Format with Ruff.
- **TypeScript:** keep the strict compiler settings in `tsconfig.base.json` (`noUncheckedIndexedAccess`, `exactOptionalPropertyTypes`, `verbatimModuleSyntax`), and use `import type` for type-only imports. Read configuration only in `backend/src/config.ts`.
- **Embedding model parity:** the backend's ONNX `all-MiniLM-L6-v2` must produce the same vectors as the worker's sentence-transformers model. Never change one model without the other.
- **Configuration:** every new environment variable goes into the matching `.env.example`, with a comment, and into the setup guide in `docs/setup_guides/`.
- **Dependencies:** commit `pyproject.toml` with `uv.lock`, and `package.json` with `core/web_app/package-lock.json`. Never edit lockfiles by hand.
- **Docs:** when you change behaviour, commands or env vars, update `README.md` and the relevant `docs/setup_guides/*.md` in the same change.

## Testing requirements

- Before you finish a change, run `uv run pytest` and `uv run ruff format --check .` for any Python change, and `npm run typecheck` and `npm run format:check` for any web app change. Report failures with their output.
- Add or update pytest tests for new or changed worker logic. Tests must run offline, without Chroma: mock HTTP and network calls.
- The web app has no test runner yet, so type-checking is the bar there. Don't add a test framework unless asked.

## Git conventions

- Write commit subjects in the imperative mood and sentence case, with no type prefix or trailing period, and say what changed and why. For example: `Add an Express backend that answers prompts from Chroma with Gemini`.
- Keep each commit to one logical change, with its code, tests and docs together.
- Commit or push only when the user asks. Work on a branch off `main` rather than committing to `main` directly, unless the user says otherwise.

## Hard boundaries

- **Never read, print, copy or commit secrets**: `.env`, `.env.*` (except `.env.example`), `*.pem`, `*.key`, SSH keys, `secrets/`. Never hard-code API keys (Gemini, Hugging Face and others). Load them from environment variables.
- **Never disable, skip or weaken tests**, type checks or compiler strictness to make a check pass. Fix the cause, or report the failure.
- **Never run destructive commands without explicit confirmation.** This covers `rm -rf` on broad paths, `git reset --hard`, `git clean -fd`, `git checkout -- .`, any force push (and never to `main`), dropping or deleting the Chroma collection, and deleting `data/chroma_db/` or `core/ingestion_worker/.data/`.
- **Never pipe remote scripts into a shell** (`curl … | sh`).
- **Never modify the guardrails** in `.claude/settings.json`, `.claude/settings.local.json` or `.claude/hooks/`. Hooks block these actions; if a hook blocks you, don't look for a workaround. Tell the user what was blocked and why.
- Don't commit generated or downloaded data (`data/*`, `.data/`, `*.zip`, `node_modules/`, `dist/`, `.venv/`).
