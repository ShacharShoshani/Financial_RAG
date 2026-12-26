import type { AskResponse, Catalog } from "./types";

/**
 * Origin of the backend API. Empty by default, so requests go to the page's
 * own origin and the Vite dev server or nginx forwards them to the backend.
 * Set VITE_API_BASE_URL at build time to call a backend on another origin
 * (that origin must then be listed in the backend's CORS_ORIGINS).
 */
const API_BASE_URL = (import.meta.env.VITE_API_BASE_URL ?? "").replace(/\/+$/, "");

/** Same limit the backend enforces on `prompt`. */
export const MAX_PROMPT_CHARS = 2000;

/** A failed request, with a message that is safe to show the user. */
export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number | null = null,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

async function readErrorMessage(response: Response): Promise<string> {
  try {
    const body: unknown = await response.json();
    if (body && typeof body === "object" && "error" in body && typeof body.error === "string") {
      return body.error;
    }
  } catch {
    // Not JSON, e.g. a proxy's HTML error page; fall through to the status text.
  }
  if (response.status === 429) return "Too many requests. Wait a few minutes and try again.";
  if (response.status === 502 || response.status === 503 || response.status === 504) {
    return "The backend is unavailable. Check that it is running.";
  }
  return `Request failed with status ${response.status}`;
}

function isAskResponse(value: unknown): value is AskResponse {
  return (
    typeof value === "object" &&
    value !== null &&
    "answer" in value &&
    typeof value.answer === "string" &&
    "model" in value &&
    typeof value.model === "string" &&
    "sources" in value &&
    Array.isArray(value.sources) &&
    "companies" in value &&
    Array.isArray(value.companies)
  );
}

export interface AskOptions {
  /**
   * The companies (tickers or names) to search, replacing the ones the backend
   * would detect in the prompt. An empty list searches every company.
   */
  tickers?: string[];
  signal?: AbortSignal;
}

/** Send a request and return the parsed JSON body, turning every failure into an `ApiError`. */
async function requestJson(path: string, init: RequestInit): Promise<unknown> {
  let response: Response;
  try {
    response = await fetch(`${API_BASE_URL}${path}`, init);
  } catch (err) {
    if (err instanceof DOMException && err.name === "AbortError") throw err;
    throw new ApiError(
      "Could not reach the backend. Check your connection and that the backend is running.",
    );
  }

  if (!response.ok) {
    throw new ApiError(await readErrorMessage(response), response.status);
  }
  return response.json().catch(() => null);
}

/** Send a prompt to `POST /api/ask` and return the grounded answer. */
export async function askBackend(
  prompt: string,
  { tickers, signal }: AskOptions = {},
): Promise<AskResponse> {
  const body = await requestJson("/api/ask", {
    method: "POST",
    headers: { "Content-Type": "application/json", Accept: "application/json" },
    body: JSON.stringify(tickers === undefined ? { prompt } : { prompt, tickers }),
    signal: signal ?? null,
  });
  if (!isAskResponse(body)) throw new ApiError("The backend returned an unexpected response.");
  return body;
}

function isCatalog(value: unknown): value is Catalog {
  return (
    typeof value === "object" &&
    value !== null &&
    "sources" in value &&
    Array.isArray(value.sources) &&
    "companies" in value &&
    Array.isArray(value.companies) &&
    "records" in value &&
    typeof value.records === "number" &&
    "firstFiled" in value &&
    "lastFiled" in value
  );
}

/** Get what the stored data covers from `GET /api/sources`. */
export async function fetchCatalog(signal?: AbortSignal): Promise<Catalog> {
  const body = await requestJson("/api/sources", {
    headers: { Accept: "application/json" },
    signal: signal ?? null,
  });
  if (!isCatalog(body)) throw new ApiError("The backend returned an unexpected response.");
  return body;
}
