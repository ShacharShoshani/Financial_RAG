import { ChromaConnectionError, ChromaNotFoundError } from "chromadb";
import { HttpError } from "../middleware/errors.js";

/** Turn a failed Chroma call into an error with a status and a message safe for the client. */
export function chromaHttpError(err: unknown, collection: string): HttpError {
  if (err instanceof ChromaConnectionError) {
    return new HttpError(503, "The vector database is unavailable. Try again later.", {
      cause: err,
    });
  }
  if (err instanceof ChromaNotFoundError) {
    return new HttpError(
      503,
      `The collection "${collection}" doesn't exist yet. Run the ingestion worker first.`,
      { cause: err },
    );
  }
  return new HttpError(502, "The vector database query failed.", { cause: err });
}
