import { MAX_DETECTED_COMPANIES } from "./companyDetection.js";
import type { Company, CompanyDirectory } from "./companyDirectory.js";
import type { GeminiClient } from "./llm.js";

/** The JSON Gemini must return: `{"tickers": ["F", "GS"]}`, empty when the question names no company. */
const TICKERS_SCHEMA = {
  type: "object",
  properties: {
    tickers: {
      type: "array",
      description:
        "US stock tickers of the companies the question names, in the order it names them",
      items: { type: "string" },
      maxItems: MAX_DETECTED_COMPANIES,
    },
  },
  required: ["tickers"],
};

function buildPrompt(question: string): string {
  return (
    "List the US stock ticker of every public company the question below names, " +
    'by its full name, a short name or a nickname, such as "Ford" (F), ' +
    '"Goldman" (GS) or "Meta" (META). ' +
    "Return an empty list if the question names no specific company, for example " +
    "when it asks about companies in general, an industry or a financial term. " +
    "Don't guess companies the question doesn't name.\n\n" +
    `Question: ${question}`
  );
}

/** Read the tickers out of Gemini's JSON, ignoring anything that isn't a string. */
function parseTickers(value: unknown): string[] {
  if (typeof value !== "object" || value === null || !("tickers" in value)) return [];
  const { tickers } = value;
  return Array.isArray(tickers)
    ? tickers.filter((ticker): ticker is string => typeof ticker === "string")
    : [];
}

/**
 * Ask Gemini which companies a question names, for when plain matching found
 * none, such as partial names ("Ford" for Ford Motor). It costs one extra
 * Gemini request.
 *
 * Only tickers on SEC's list are kept, so an invented or misspelled ticker
 * can't filter the search down to nothing. Any failure returns no companies:
 * the question is then searched without a filter, as if this never ran.
 */
export async function extractCompaniesWithLlm(
  question: string,
  llm: GeminiClient,
  directory: CompanyDirectory,
): Promise<Company[]> {
  let tickers: string[];
  try {
    tickers = parseTickers(await llm.generateJson(buildPrompt(question), TICKERS_SCHEMA));
  } catch (err) {
    console.warn(
      "Company extraction with Gemini failed, so the question is searched without a company filter:",
      err instanceof Error ? err.message : err,
    );
    return [];
  }

  const found = new Map<string, Company>();
  for (const ticker of tickers) {
    const company = directory.findByTicker(ticker.trim());
    if (company && found.size < MAX_DETECTED_COMPANIES) found.set(company.key, company);
  }
  return [...found.values()];
}
