/**
 * Runtime configuration read from environment variables.
 *
 * Variable names match the ingestion worker's .env where they overlap, so the
 * two services can point at the same Chroma collection and Gemini model.
 */

function required(name: string): string {
  const value = process.env[name]?.trim();
  if (!value) {
    throw new Error(`Missing required environment variable ${name}`);
  }
  return value;
}

function optional(name: string, fallback: string): string {
  return process.env[name]?.trim() || fallback;
}

/** An optional variable with no default: null when unset or blank. */
function optionalOrNull(name: string): string | null {
  return process.env[name]?.trim() || null;
}

function boolean(name: string, fallback: boolean): boolean {
  const raw = process.env[name]?.trim().toLowerCase();
  if (!raw) return fallback;
  if (raw === "true") return true;
  if (raw === "false") return false;
  throw new Error(`Environment variable ${name} must be "true" or "false", got "${raw}"`);
}

function positiveInt(name: string, fallback: number): number {
  const raw = process.env[name]?.trim();
  if (!raw) return fallback;
  const value = Number(raw);
  if (!Number.isInteger(value) || value <= 0) {
    throw new Error(`Environment variable ${name} must be a positive integer, got "${raw}"`);
  }
  return value;
}

export interface Config {
  port: number;
  corsOrigins: string[];
  rateLimitMax: number;
  chroma: {
    host: string;
    port: number;
    collection: string;
  };
  /** The most chunks passed to Gemini per question. */
  retrievalTopK: number;
  /** Chunks retrieved by each search a question is split into. */
  retrievalTopKPerSearch: number;
  /** Ask Gemini for the companies when matching finds none in a question. */
  companyLlmFallback: boolean;
  gemini: {
    apiKey: string;
    modelName: string;
  };
  sec: {
    /** Sent in the User-Agent the SEC requires. Null turns company detection off. */
    contactEmail: string | null;
    appName: string;
  };
}

export function loadConfig(): Config {
  return {
    port: positiveInt("PORT", 3000),
    corsOrigins: optional("CORS_ORIGINS", "")
      .split(",")
      .map((origin) => origin.trim())
      .filter(Boolean),
    rateLimitMax: positiveInt("RATE_LIMIT_MAX", 100),
    chroma: {
      host: optional("CHROMA_HOST", "localhost"),
      port: positiveInt("CHROMA_PORT", 8000),
      collection: optional("CHROMA_COLLECTION", "financial_chunks"),
    },
    retrievalTopK: positiveInt("RETRIEVAL_TOP_K", 70),
    retrievalTopKPerSearch: positiveInt("RETRIEVAL_TOP_K_PER_SEARCH", 10),
    companyLlmFallback: boolean("COMPANY_LLM_FALLBACK", true),
    gemini: {
      apiKey: required("GEMINI_API_KEY"),
      modelName: required("GEMINI_MODEL_NAME"),
    },
    sec: {
      contactEmail: optionalOrNull("SEC_CONTACT_EMAIL"),
      appName: optional("APP_NAME", "FinancialRAGBackend/1.0"),
    },
  };
}
