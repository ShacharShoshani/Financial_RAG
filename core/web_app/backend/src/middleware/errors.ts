import type { ErrorRequestHandler, RequestHandler } from "express";

export interface HttpErrorOptions {
  /** The underlying error, logged on the server but never sent to the client. */
  cause?: unknown;
  /** Sent as a Retry-After header, telling the client how long to wait before retrying. */
  retryAfterSeconds?: number;
}

/** An error whose message is safe to show the client, with the HTTP status to send. */
export class HttpError extends Error {
  readonly retryAfterSeconds: number | undefined;

  constructor(
    readonly status: number,
    message: string,
    options: HttpErrorOptions = {},
  ) {
    super(message, { cause: options.cause });
    this.name = "HttpError";
    this.retryAfterSeconds = options.retryAfterSeconds;
  }
}

export const notFoundHandler: RequestHandler = (req, res) => {
  res.status(404).json({ error: `No route for ${req.method} ${req.path}` });
};

export const errorHandler: ErrorRequestHandler = (err, _req, res, _next) => {
  if (err instanceof HttpError) {
    // Server-side failures, such as an upstream service being down, need the cause in the log.
    if (err.status >= 500) console.error(err);
    if (err.retryAfterSeconds !== undefined) {
      res.set("Retry-After", String(err.retryAfterSeconds));
    }
    res.status(err.status).json({ error: err.message });
    return;
  }

  // Errors raised by Express's own middleware, such as body-parser's 400 for
  // malformed JSON or 413 for an oversized body, carry a client-facing status.
  const status = typeof err?.status === "number" ? err.status : 500;
  if (status >= 500) {
    console.error(err);
    res.status(status).json({ error: "Internal server error" });
    return;
  }
  res.status(status).json({ error: err.message ?? "Bad request" });
};
