# API spec

The backend's HTTP API. [`openapi.yaml`](openapi.yaml) is the full OpenAPI 3.1 description of every field and status. Open it in an OpenAPI viewer such as [Swagger Editor](https://editor.swagger.io), or import it into an API client.

The spec is written by hand. When you change a route, a response type or an error in [`core/web_app/backend/src/`](../../core/web_app/backend/src/), update it in the same change.

| Endpoint | Purpose |
|---|---|
| `POST /api/ask` | Answer a question from the stored facts, with sources |
| `GET /api/sources` | List the stored sources, companies and filing dates |
| `GET /health` | Report that the server is listening. It doesn't check Chroma or Gemini |

## Base URL

| Setup | URL |
|---|---|
| Backend directly (npm or Docker) | `http://localhost:3000` |
| Through nginx in Docker | `http://localhost:8080` (`/api` only) |
| Through the Vite dev server | `http://localhost:5173` (`/api` only) |

There is no authentication. Browsers on another origin are blocked unless `CORS_ORIGINS` lists that origin.

## Example

```bash
curl http://localhost:3000/api/ask \
  -H "Content-Type: application/json" \
  -d '{"prompt": "Compare their operating income", "tickers": ["AAPL", "Microsoft"]}'
```

`tickers` controls which companies are searched:

| `tickers` | Companies searched |
|---|---|
| Left out | Those detected in the prompt, or every company if none is detected |
| `["AAPL", "Microsoft"]` | Exactly these. Tickers and full company names both work |
| `[]` | Every company |

Citations such as `[2]` in `answer` refer to the entry in `sources` with that `rank`. `sources` lists every excerpt Gemini was given, not only the cited ones.

A `200` doesn't always mean that facts were found. Check `hasFacts` on each entry in `companies`: when it is `false` for all of them, `answer` explains that nothing is stored and `sources` is empty.

## Errors

Errors have a JSON body with a message that is safe to show users:

```json
{ "error": "\"prompt\" must be at most 2000 characters" }
```

The exception is `429`, whose body is plain text. Errors that nginx itself returns are HTML, so check the `Content-Type` before parsing.

| Status | Meaning | Retry? |
|---|---|---|
| `400` | Malformed JSON, or an invalid `prompt` or `tickers` | No, fix the request |
| `404` | No such route or method | No |
| `413` | Body over 16 KB | No, shorten it |
| `429` | Over the rate limit | After `Retry-After` seconds |
| `500` | Unexpected server error | Check the server log |
| `502` | Gemini or the Chroma query failed, or Gemini returned no answer | Maybe. A bad API key or model name also causes this |
| `503` | Chroma is down, the collection doesn't exist yet, or Gemini's quota is used up | Later. The quota error includes `Retry-After` |
| `504` | Gemini took too long | Yes |

## Rate limit

Each client IP may send 100 requests per 15 minutes to `/api` (set by `RATE_LIMIT_MAX`). Failed requests count too. Responses report the remaining allowance in the `RateLimit` and `RateLimit-Policy` headers. Through nginx, all clients share one allowance (see [Known limitations](../architecture/README.md#known-limitations)).
