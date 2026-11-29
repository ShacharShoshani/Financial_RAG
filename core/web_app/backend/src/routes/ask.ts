import { Router } from "express";
import { HttpError } from "../middleware/errors.js";
import type { RagService } from "../services/rag.js";

const MAX_PROMPT_CHARS = 2000;

/**
 * POST /api/ask
 *   body:     { "prompt": "What was Apple's revenue in 2023?" }
 *   response: { "answer": "...", "model": "...", "sources": [...] }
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

    // Express 5 forwards a rejected promise from an async handler to the error handler.
    res.json(await rag.answer(prompt.trim()));
  });

  return router;
}
