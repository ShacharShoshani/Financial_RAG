# Frontend: Environment Setup

This guide covers running the chat UI in [`core/web_app/frontend/`](../../core/web_app/frontend/). The frontend is a React 19 + TypeScript app built with Vite, in the `@financial-rag/frontend` package of the npm workspace at [`core/web_app/`](../../core/web_app/).

The main page is a chat. Each prompt goes to the backend's `POST /api/ask`. The answer appears with its model name and a collapsible list of the SEC excerpts it cites. Answers are rendered from the Markdown Gemini writes (bold text, lists and tables) with `react-markdown`, without raw HTML or images. Each `[n]` citation shows as a small numbered badge: clicking it opens the sources list and highlights excerpt `n`. Above each answer, chips such as "Apple Inc. (AAPL) ✕" show the companies the search was limited to, or "all companies". Removing a chip, or adding a company by ticker or name, asks the question again with that list and replaces the answer. A company with no stored facts shows as a dashed chip marked "no data". The conversation is saved in the browser's `localStorage`, so it survives a reload. **Clear chat** deletes it. The header links to the source code on GitHub; the address is `REPO_URL` in `src/components/links.ts`.

A second page, **Data sources** (`#/sources`), shows what the answers draw on: each source with a link and description, the range of filing dates, and the covered companies with a search by name or ticker. Clicking a column header sorts the companies by it, and clicking again reverses the order. It reads them from the backend's `GET /api/sources`.

## How it's organised

| Path | Role |
|------|------|
| [`src/messaging/`](../../core/web_app/frontend/src/messaging/) | Everything that talks to the backend or stores messages. Components import only from its `index.ts` |
| `src/messaging/api.ts` | `askBackend()` sends the prompt with the Fetch API and turns failures into an `ApiError` with a message the user can read. `fetchCatalog()` gets the data for the sources page |
| `src/messaging/storage.ts` | The `MessageStore` interface and its `localStorage` implementation. To keep messages somewhere else later, such as the backend, add another `MessageStore` and pass it to `useChat` |
| `src/messaging/useChat.ts` | React hook that holds the messages, sends prompts, re-asks an answer with other companies (`refine`), saves every change and cancels a pending request on **Clear chat** |
| [`src/components/`](../../core/web_app/frontend/src/components/) | The chat page, message bubbles, company chips and input box, and the data sources page. `src/App.tsx` picks the page from the URL's hash |

The browser always calls `/api/...` on the page's own origin. In development the Vite dev server forwards those requests to the backend; in Docker, nginx does. The browser never makes a cross-origin request, so the backend's `CORS_ORIGINS` doesn't need an entry for the frontend.

## Run with npm

Prerequisites: Node 26.13.1 (see the [backend guide](backend.md#prerequisites)) and a running backend on port 3000, started either with `npm run dev:backend` or with `docker compose up -d backend`.

```bash
cd core/web_app
nvm use
npm install
npm run dev:frontend    # http://localhost:5173, hot reload on file changes
```

| Variable | Used by | Default | Description |
|----------|---------|---------|-------------|
| `BACKEND_URL` | Vite dev and preview servers | `http://localhost:3000` | Where `/api` requests are forwarded |
| `VITE_API_BASE_URL` | the built app | empty | Backend origin to call directly instead of the page's own origin. Add that origin to the backend's `CORS_ORIGINS` if you set it |

Other scripts, run from `core/web_app`:

```bash
npm run build --workspace=@financial-rag/frontend     # type-check, then bundle into frontend/dist/
npm run preview --workspace=@financial-rag/frontend   # serve dist/ on http://localhost:4173
npm run typecheck                                     # type-check every workspace package
```

## Run with Docker

The `frontend` service in [`docker-compose.yml`](../../docker-compose.yml) builds the app with [`frontend/Dockerfile`](../../core/web_app/frontend/Dockerfile) and serves it with nginx. From the repository root:

```bash
docker compose up -d --build     # Chroma, Jaeger, backend and frontend
```

Then open <http://localhost:8080>. [`nginx.conf`](../../core/web_app/frontend/nginx.conf) serves the static files and forwards `/api/` to the `backend` service. After you change frontend code, rebuild it with `docker compose up -d --build frontend`.

About the image:

- A Node 26.13.1 stage runs `npm ci` and `vite build`; only the resulting `dist/` goes into the final `nginxinc/nginx-unprivileged` image, which runs as a non-root user on port 8080.
- nginx sends a strict Content-Security-Policy and other security headers, caches the content-hashed files in `/assets/` for a year, and marks `index.html` `no-cache` so a new build shows up on the next reload.
- nginx resolves `backend` on each request, so the frontend starts even if the backend isn't up yet. Until it is, requests return `502`, and the chat shows "The backend is unavailable".
