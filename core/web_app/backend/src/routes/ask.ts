import { Router } from "express";
import { HttpError } from "../middleware/errors.js";
import type { RagService } from "../services/rag.js";

const MAX_PROMPT_CHARS = 2000;
const MAX_TICKERS = 10;
const MAX_TICKER_CHARS = 100;

/** Validate the optional `tickers` field: undefined when absent, else the trimmed entries. */
function parseTickers(value: unknown): string[] | undefined {
  if (value === undefined) return undefined;
  if (
    !Array.isArray(value) ||
    value.length > MAX_TICKERS ||
    !value.every(
      (entry) =>
        typeof entry === "string" && entry.trim() !== "" && entry.length <= MAX_TICKER_CHARS,
    )
  ) {
    throw new HttpError(
      400,
      `"tickers" must be an array of at most ${MAX_TICKERS} non-empty strings of up to ${MAX_TICKER_CHARS} characters`,
    );
  }
  return value.map((entry: string) => entry.trim());
}

/**
 * POST /api/ask
 *   body:     { "prompt": "What was Apple's revenue in 2023?", "tickers": ["AAPL"] }
 *   response: { "answer": "...", "model": "...", "sources": [...], "companies": [...] }
 *
 * `tickers` is optional. Without it, the companies are detected from the
 * prompt. With it, those companies (tickers or names) are searched instead,
 * and an empty list searches every company.
 */
export function createAskRouter(rag: RagService): Router {
  const router = Router();

  router.post("/ask", async (req, res) => {
    const prompt: unknown = req.body?.prompt;
    if (typeof prompt !== "string" || !prompt.trim()) {
      throw new HttpError(400, 'Request body must be JSON with a non-empty string "prompt" field');
    }
    if (prompt.length > MAX_PROMPT_CHARS) {
      throw new HttpError(400, `"prompt" must be at most ${MAX_PROMPT_CHARS} characters`);
    }

    const tickers = parseTickers(req.body?.tickers);

    // Express 5 forwards a rejected promise from an async handler to the error handler.
    res.json(await rag.answer(prompt.trim(), tickers));
  });

  return router;
}
