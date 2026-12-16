import type { Company, CompanyDirectory } from "./companyDirectory.js";

/** At most this many companies are detected in one question; the rest are ignored. */
export const MAX_DETECTED_COMPANIES = 5;

/** A word of text, lower-cased for lookups, with its position for overlap checks. */
export interface Word {
  /** The word as written, minus any possessive "'s" and apostrophes. */
  text: string;
  lower: string;
  start: number;
  end: number;
}

// Trailing words that SEC's formal names add and people leave out when they
// write about a company: "MICROSOFT CORP", "Amazon.com, Inc.", "JPMORGAN CHASE & CO".
const NAME_SUFFIXES = new Set([
  "inc",
  "incorporated",
  "corp",
  "corporation",
  "co",
  "company",
  "ltd",
  "limited",
  "plc",
  "llc",
  "lp",
  "llp",
  "sa",
  "nv",
  "ag",
  "se",
  "ab",
  "asa",
  "spa",
  "bv",
  "holding",
  "holdings",
  "group",
  "com",
  "reit",
  "and",
]);

// Capitalized words that open or fill a question, and the financial terms it
// asks about. A single-word company name never matches one of these.
const QUESTION_WORDS = new Set([
  "what",
  "how",
  "why",
  "when",
  "which",
  "who",
  "compare",
  "describe",
  "show",
  "give",
  "list",
  "tell",
  "explain",
  "summarize",
  "summarise",
  "find",
  "did",
  "does",
  "was",
  "were",
  "are",
  "has",
  "have",
  "the",
  "and",
  "for",
  "with",
  "its",
  "their",
  "revenue",
  "revenues",
  "income",
  "profit",
  "sales",
  "earnings",
  "net",
  "total",
  "quarter",
  "quarterly",
  "annual",
  "year",
  "fiscal",
  "cash",
  "debt",
  "assets",
  "growth",
  "price",
  "stock",
  "shares",
  "dividend",
  "dividends",
  "margin",
  "margins",
]);

// Upper-case abbreviations common in financial questions. Some are also tickers
// (AI is C3.ai), so they match only with a $ prefix, like $AI.
const ACRONYMS = new Set([
  "AI",
  "API",
  "CEO",
  "CFO",
  "COO",
  "EBIT",
  "EBITDA",
  "EPS",
  "ESG",
  "ETF",
  "EU",
  "EV",
  "FCF",
  "FX",
  "FY",
  "GAAP",
  "IFRS",
  "IPO",
  "IT",
  "LLM",
  "MD",
  "OK",
  "PE",
  "PP",
  "QOQ",
  "RD",
  "ROA",
  "ROE",
  "ROI",
  "SEC",
  "UK",
  "US",
  "USA",
  "USD",
  "YOY",
  "YTD",
]);

/**
 * Collapse dotted initials so "U.S." and "L.P." read as the words "US" and
 * "LP", the same way in company names and in questions.
 */
function collapseInitials(text: string): string {
  return text.replace(/\b(\p{L})\.(?=\p{L}\b)/gu, "$1");
}

/** Split text into words. "&" counts as the word "and"; "Apple's" becomes "Apple". */
export function splitWords(text: string): Word[] {
  const words: Word[] = [];
  for (const match of text.matchAll(/[\p{L}\p{N}]+(?:['’][\p{L}]+)*|&/gu)) {
    const raw = match[0] === "&" ? "and" : match[0];
    const cleaned = raw.replace(/['’]s$/i, "").replace(/['’]/g, "");
    if (!cleaned) continue;
    words.push({
      text: cleaned,
      lower: cleaned.toLowerCase(),
      start: match.index,
      end: match.index + match[0].length,
    });
  }
  return words;
}

/**
 * The words people use for a company, from its SEC name: "MICROSOFT CORP" ->
 * ["microsoft"], "US BANCORP \DE\" -> ["us", "bancorp"]. Null if nothing is left.
 */
export function normalizeName(secName: string): string[] | null {
  // Drop state-of-incorporation and similar tags such as \DE\, /MD/ and /NEW/,
  // and a trailing one such as /ADR.
  const withoutTags = secName.replace(/[\\/][^\\/]*[\\/]/g, " ").replace(/[\\/][^\\/]*$/, " ");
  const words = splitWords(collapseInitials(withoutTags)).map((word) => word.lower);

  if (words[0] === "the") words.shift();
  while (words.length > 0 && NAME_SUFFIXES.has(words.at(-1) ?? "")) words.pop();

  // A one- or two-letter name would match too much ordinary text.
  if (words.length === 0 || (words.length === 1 && (words[0]?.length ?? 0) <= 2)) return null;
  return words;
}

/** Whether a single word may stand for a company: long enough and not a question word. */
export function canBeSingleWordName(word: string): boolean {
  return word.length >= 3 && !QUESTION_WORDS.has(word);
}

/** Normalize a ticker as typed (BRK.B, $brk-b) to SEC's form (BRK-B). */
export function normalizeTicker(ticker: string): string {
  return ticker.replace(/^\$/, "").replace(/\./g, "-").toUpperCase();
}

function startsWithCapital(word: string): boolean {
  const first = word[0];
  return first !== undefined && first !== first.toLowerCase();
}

/**
 * Find the companies a question names, in the order it names them.
 *
 * Company names match case-insensitively when they have several words ("bank
 * of america"). A one-word name ("Apple", "Target", "Visa") is often
 * an everyday word too, so it matches only when capitalized. Tickers match when
 * written in upper case ("AAPL"), or in any case with a $ prefix ("$aapl");
 * one-letter tickers and common abbreviations (A, AI, EPS) need the $.
 */
export function detectCompanies(question: string, directory: CompanyDirectory): Company[] {
  const text = collapseInitials(question);
  // Keyed by company, with where the question first names it.
  const found = new Map<string, { company: Company; position: number }>();
  const add = (company: Company, position: number) => {
    const seen = found.get(company.key);
    if (!seen) found.set(company.key, { company, position });
    else seen.position = Math.min(seen.position, position);
  };

  // Names first, longest match at each position.
  const words = splitWords(text);
  const nameSpans: Array<[number, number]> = [];
  for (let i = 0; i < words.length;) {
    let matched = 0;
    for (let n = Math.min(directory.maxNameWords, words.length - i); n >= 1; n--) {
      const span = words.slice(i, i + n);
      const company = directory.findByNameWords(span.map((word) => word.lower));
      if (!company) continue;
      const first = span[0];
      if (n === 1 && first && (!startsWithCapital(first.text) || !canBeSingleWordName(first.lower)))
        continue;
      add(company, first?.start ?? 0);
      nameSpans.push([span[0]?.start ?? 0, span.at(-1)?.end ?? 0]);
      matched = n;
      break;
    }
    i += Math.max(matched, 1);
  }

  // Then tickers, skipping any inside a matched name (the "AT" in "AT&T").
  const inName = (start: number, end: number) =>
    nameSpans.some(([spanStart, spanEnd]) => start < spanEnd && end > spanStart);
  for (const match of text.matchAll(
    /(?<![\p{L}\p{N}$])(\$?)(\p{L}[\p{L}\p{N}]{0,5}(?:[.-]\p{L}{1,2})?)(?![\p{L}\p{N}])/gu,
  )) {
    const [whole, dollar, symbol] = match;
    if (!symbol || inName(match.index, match.index + whole.length)) continue;
    const ticker = normalizeTicker(symbol);
    if (!dollar) {
      // Without a $, only a deliberate upper-case symbol counts.
      if (symbol !== symbol.toUpperCase() || ticker.length < 2 || ACRONYMS.has(ticker)) continue;
    }
    const company = directory.findByTicker(ticker);
    if (company) add(company, match.index);
  }

  return [...found.values()]
    .sort((a, b) => a.position - b.position)
    .slice(0, MAX_DETECTED_COMPANIES)
    .map(({ company }) => company);
}
