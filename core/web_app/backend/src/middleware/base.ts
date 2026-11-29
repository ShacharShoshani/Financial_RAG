import express, { type Express } from "express";
import helmet from "helmet";
import cors from "cors";
import morgan from "morgan";
import { rateLimit } from "express-rate-limit";
import type { Config } from "../config.js";

const RATE_LIMIT_WINDOW_MS = 15 * 60 * 1000;
// A prompt is short text; anything bigger is a mistake or abuse.
const JSON_BODY_LIMIT = "16kb";

/**
 * Register the protection and request-logging middleware every route shares.
 *
 * Call this on the app before mounting any routes: Express runs middleware in
 * registration order, so anything mounted earlier would skip these checks.
 */
export function applyBaseMiddleware(app: Express, config: Config): void {
  // Parse each query parameter to a single string, keeping the last value when
  // one repeats (?a=1&a=2 -> "2"), so handlers never receive an array or nested
  // object (HTTP parameter pollution). Express 5 made req.query a read-only
  // getter, so middleware like hpp that reassigns it no longer has any effect;
  // replacing the parser is the supported way to control it.
  app.set("query parser", (query: string) => Object.fromEntries(new URLSearchParams(query)));

  // Express advertises itself in an `X-Powered-By` header; helmet removes it,
  // but disable it explicitly so it stays off even if helmet is reconfigured.
  app.disable("x-powered-by");

  // Log every request first, so requests rejected by the checks below still show up.
  app.use(morgan(process.env.NODE_ENV === "production" ? "combined" : "dev"));

  // Secure HTTP response headers (CSP, HSTS, X-Content-Type-Options, ...).
  app.use(helmet());

  // Only the listed origins may call the API from a browser. Thunder Client,
  // curl and other non-browser clients send no Origin header and are unaffected.
  app.use(cors({ origin: config.corsOrigins, methods: ["GET", "POST"] }));

  // Cap requests per client IP on the API, since each one costs a Gemini call.
  app.use(
    "/api",
    rateLimit({
      windowMs: RATE_LIMIT_WINDOW_MS,
      limit: config.rateLimitMax,
      standardHeaders: "draft-8",
      legacyHeaders: false,
    }),
  );

  // Parse JSON bodies, rejecting oversized ones.
  app.use(express.json({ limit: JSON_BODY_LIMIT }));
}
