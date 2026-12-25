import type { Company } from "./companyDirectory.js";
import type { GeminiClient } from "./llm.js";

/** At most this many searches are run for one question; the rest are ignored. */
const MAX_SEARCHES = 30;

/**
 * The kinds of period a fact can cover, and how its sentence words them. The
 * wording follows the ingestion worker's `_describe_period`.
 */
const PERIOD_WORDING = {
  quarter: " for the quarter",
  year_to_date: " for the 9-month period",
  fiscal_year: " for the fiscal year",
  point_in_time: " as of",
  any: "",
} as const;

type Period = keyof typeof PERIOD_WORDING;

/** One short search, covering a single metric of a single company. */
export interface Search {
  /** The text to embed, worded like the stored facts. */
  query: string;
  /** The company to limit the search to, or null to search every company. */
  company: Company | null;
}

/** The ticker Gemini refers to a company by. */
function tickerOf(company: Company): string {
  return company.tickers[0] ?? company.name;
}

/**
 * The JSON Gemini must return: `{"searches": [{"company": "NVDA", "metric":
 * "Gross Profit", "period": "quarter"}]}`. `company` is one of the given
 * tickers, or without any, the name of a company the question mentions, if any.
 */
function searchesSchema(companies: readonly Company[]): Record<string, unknown> {
  const limited = companies.length > 0;
  return {
    type: "object",
    properties: {
      searches: {
        type: "array",
        items: {
          type: "object",
          properties: {
            company: limited
              ? { type: "string", enum: companies.map(tickerOf) }
              : { type: "string", description: "Company the question names. Omit if none" },
            metric: { type: "string", description: "Standard US GAAP XBRL label of one metric" },
            period: { type: "string", enum: Object.keys(PERIOD_WORDING) },
          },
          required: limited ? ["company", "metric", "period"] : ["metric", "period"],
        },
        minItems: 1,
        maxItems: MAX_SEARCHES,
      },
    },
    required: ["searches"],
  };
}

function buildPrompt(question: string, companies: readonly Company[]): string {
  const companyList = companies
    .map((company) => `- ${tickerOf(company)}: ${company.name}`)
    .join("\n");

  return (
    "Break the question below into searches over a database of facts from SEC " +
    "filings. Each fact is one sentence about one metric, named by its XBRL label, " +
    'for example "Apple Inc. (AAPL) reported Net Income (Loss) Attributable to Parent ' +
    'of 93,736,000,000 USD for the fiscal year from 2023-10-01 to 2024-09-28."\n\n' +
    "Rules:\n" +
    "- Return one search per company, metric and kind of period.\n" +
    "- Write the metric as its standard US GAAP XBRL label, not in everyday words: " +
    '"Net Income (Loss) Attributable to Parent" for net income or profit, "Revenues" for ' +
    'revenue or sales, "Operating Income (Loss)" for operating profit, "Net Cash Provided ' +
    'by (Used in) Operating Activities" for operating cash flow.\n' +
    "- For the period, use quarter, year_to_date or fiscal_year as the question asks, " +
    "point_in_time for balance sheet amounts such as assets, debt or cash, and any if the " +
    "question doesn't say.\n" +
    "- Don't repeat a search for several dates: one search finds a metric's facts for all of them.\n" +
    "- If a metric has to be calculated, such as a margin or free cash flow, search for each " +
    "reported amount it is calculated from.\n" +
    "- If the question is broad, such as asking how a company is doing, search for the main " +
    "metrics: revenue, net income, operating income, total assets, total liabilities, cash and " +
    "operating cash flow.\n" +
    "- Don't add metrics that a specific question doesn't need.\n\n" +
    (companyList
      ? `Search only these companies, covering each one the question applies to:\n${companyList}\n\n`
      : "") +
    `Question: ${question}`
  );
}

function isPeriod(value: unknown): value is Period {
  return typeof value === "string" && Object.hasOwn(PERIOD_WORDING, value);
}

/**
 * Word a search like the sentences the ingestion worker stores. Short everyday
 * phrases aren't enough: "NVIDIA net income for the quarter" is closer to a dozen
 * other "... Income (Loss) ..." facts than to net income itself, which this
 * wording ranks first.
 */
function toQuery(subject: string, metric: string, period: Period): string {
  return `${subject} reported ${metric}${PERIOD_WORDING[period]}`.trim();
}

/** Read the searches out of Gemini's JSON, ignoring malformed, unknown-company and repeated ones. */
function parseSearches(value: unknown, companies: readonly Company[]): Search[] {
  if (typeof value !== "object" || value === null || !("searches" in value)) return [];
  if (!Array.isArray(value.searches)) return [];

  const byTicker = new Map(companies.map((company) => [tickerOf(company), company]));
  const unique = new Map<string, Search>();
  for (const entry of value.searches as unknown[]) {
    if (typeof entry !== "object" || entry === null) continue;
    if (!("metric" in entry) || typeof entry.metric !== "string" || !entry.metric.trim()) continue;
    const metric = entry.metric.trim();
    const period = "period" in entry && isPeriod(entry.period) ? entry.period : "any";
    const named = "company" in entry && typeof entry.company === "string" ? entry.company : "";

    if (companies.length === 0) {
      const query = toQuery(named.trim(), metric, period);
      unique.set(query, { query, company: null });
      continue;
    }
    const company = byTicker.get(named);
    // Without its company, the search would let other companies' facts in.
    if (!company) continue;
    const query = toQuery(`${company.name} (${tickerOf(company)})`, metric, period);
    unique.set(query, { query, company });
  }
  return [...unique.values()].slice(0, MAX_SEARCHES);
}

/**
 * Ask Gemini to split a question into one search per company and metric. A
 * question about five metrics, embedded as one vector, matches none of them
 * strongly, while a search for a single metric ranks its facts first. It costs
 * one extra Gemini request.
 *
 * Returns no searches on any failure: the caller then searches with the
 * question itself.
 */
export async function splitIntoSearches(
  question: string,
  companies: readonly Company[],
  llm: GeminiClient,
): Promise<Search[]> {
  try {
    const json = await llm.generateJson(
      buildPrompt(question, companies),
      searchesSchema(companies),
    );
    
    return parseSearches(json, companies);
  } catch (err) {
    console.warn(
      "Splitting the question with Gemini failed, so it is searched as a whole:",
      err instanceof Error ? err.message : err,
    );
    return [];
  }
}
