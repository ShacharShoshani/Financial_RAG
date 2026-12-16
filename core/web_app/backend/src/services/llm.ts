import { ApiError, GoogleGenAI, type GenerateContentConfig } from "@google/genai";
import type { Config } from "../config.js";
import { HttpError } from "../middleware/errors.js";

// Retry rate-limit and server errors (408, 429, 5xx) a couple of times with
// exponential backoff, keeping the total wait short enough for an HTTP request.
// A quota that is used up for the day still fails once the retries run out.
const RETRY_ATTEMPTS = 3;
const RETRY_MAX_DELAY_SECONDS = 8;
// Upper bound for one attempt, so a hung call doesn't hold the request open.
const ATTEMPT_TIMEOUT_MS = 30_000;
// Suggested wait, sent as Retry-After, when Gemini's quota is exhausted.
const QUOTA_RETRY_AFTER_SECONDS = 60;

export class GeminiClient {
  private readonly client: GoogleGenAI;

  constructor(private readonly config: Config["gemini"]) {
    this.client = new GoogleGenAI({
      apiKey: config.apiKey,
      httpOptions: {
        timeout: ATTEMPT_TIMEOUT_MS,
        retryOptions: { attempts: RETRY_ATTEMPTS, maxDelay: RETRY_MAX_DELAY_SECONDS },
      },
    });
  }

  get modelName(): string {
    return this.config.modelName;
  }

  async generate(prompt: string): Promise<string> {
    return this.request(prompt);
  }

  /**
   * Ask for JSON that follows `schema` (a JSON Schema). Gemini constrains its
   * output to the schema, but the caller should still validate the result.
   */
  async generateJson(prompt: string, schema: Record<string, unknown>): Promise<unknown> {
    const text = await this.request(prompt, {
      responseMimeType: "application/json",
      responseJsonSchema: schema,
    });
    try {
      return JSON.parse(text);
    } catch (err) {
      throw new HttpError(502, "The language model returned invalid JSON.", { cause: err });
    }
  }

  private async request(prompt: string, config?: GenerateContentConfig): Promise<string> {
    let response;
    try {
      response = await this.client.models.generateContent({
        model: this.config.modelName,
        contents: prompt,
        ...(config && { config }),
      });
    } catch (err) {
      throw toHttpError(err);
    }

    const text = response.text?.trim();
    if (!text) {
      // No text usually means the prompt or the answer was blocked, for example by safety filters.
      const reason =
        response.promptFeedback?.blockReason ?? response.candidates?.[0]?.finishReason ?? "unknown";
      throw new HttpError(502, `The language model returned no answer (reason: ${reason}).`);
    }
    return text;
  }
}

/** Turn a failed Gemini call into an error with a status and a message safe for the client. */
function toHttpError(err: unknown): HttpError {
  if (err instanceof ApiError) {
    if (err.status === 429) {
      return new HttpError(503, "The language model's usage quota is exhausted. Try again later.", {
        cause: err,
        retryAfterSeconds: QUOTA_RETRY_AFTER_SECONDS,
      });
    }
    if (err.status === 408 || err.status === 504) {
      return new HttpError(504, "The language model took too long to respond.", { cause: err });
    }
    if (err.status >= 500) {
      return new HttpError(502, "The language model is unavailable. Try again later.", {
        cause: err,
      });
    }
    // 400, 401, 403, 404: a bad API key, an unknown model name or a rejected request,
    // which the server's configuration has to fix, not the client.
    return new HttpError(502, "The language model rejected the request.", { cause: err });
  }
  if (err instanceof Error && (err.name === "AbortError" || err.name === "TimeoutError")) {
    return new HttpError(504, "The language model took too long to respond.", { cause: err });
  }
  // Network failures (DNS, connection refused) surface from fetch as a TypeError.
  if (err instanceof TypeError) {
    return new HttpError(502, "Could not reach the language model.", { cause: err });
  }
  return new HttpError(500, "Internal server error", { cause: err });
}
