import type { Config } from "../config.js";
import { normalizeName, normalizeTicker } from "./companyDetection.js";

/** SEC's list of every company with a ticker: ticker, name and CIK. Under 1 MB. */
const COMPANY_TICKERS_URL = "https://www.sec.gov/files/company_tickers.json";
const DOWNLOAD_TIMEOUT_MS = 30_000;
// Retry a failed download after 5 s, doubling up to 10 minutes between attempts.
const RETRY_INITIAL_DELAY_MS = 5_000;
const RETRY_MAX_DELAY_MS = 10 * 60_000;

export interface Company {
  /** Identifies the company: its CIK, or for a ticker SEC doesn't list, the ticker. */
  key: string;
  /** SEC's name for the company, such as "MICROSOFT CORP". */
  name: string;
  /**
   * Every ticker of the company, as SEC lists them. The ingestion worker stores
   * a company's facts under its first ticker (GOOGL, not GOOG), so the first is
   * the one shown to the user, and retrieval filters on all of them.
   */
  tickers: string[];
}

interface TickerEntry {
  cik_str: number | string;
  ticker: string;
  title: string;
}

function isTickerEntry(value: unknown): value is TickerEntry {
  return (
    typeof value === "object" &&
    value !== null &&
    "cik_str" in value &&
    (typeof value.cik_str === "number" || typeof value.cik_str === "string") &&
    "ticker" in value &&
    typeof value.ticker === "string" &&
    "title" in value &&
    typeof value.title === "string"
  );
}

/**
 * The companies SEC lists, held in memory and indexed for matching questions
 * against tickers and names. Empty until the list downloads; until then every
 * lookup misses, so questions are answered without a company filter.
 */
export class CompanyDirectory {
  private byTicker = new Map<string, Company>();
  private byName = new Map<string, Company>();
  // Names with the spaces removed, so "Exxon Mobil" finds "ExxonMobil" and "JP Morgan" "JPMorgan".
  private byCompactName = new Map<string, Company>();
  private _maxNameWords = 0;
  private _size = 0;

  constructor(private readonly config: Config["sec"]) {}

  /** How many companies are loaded: 0 until the download succeeds. */
  get size(): number {
    return this._size;
  }

  /** The longest normalized name, in words, so matching knows how far to look ahead. */
  get maxNameWords(): number {
    return this._maxNameWords;
  }

  /**
   * Download the list in the background, retrying with backoff until it
   * succeeds. Returns at once and never throws, so startup isn't blocked.
   */
  startLoading(): void {
    if (!this.config.contactEmail) {
      console.warn(
        "SEC_CONTACT_EMAIL is not set, so company detection is off and every question searches all companies.",
      );
      return;
    }
    const userAgent = `${this.config.appName} (${this.config.contactEmail})`;

    const attempt = async (delayMs: number): Promise<void> => {
      try {
        this.load(await downloadTickers(userAgent));
        console.log(
          `Loaded ${this._size.toLocaleString("en-US")} companies from SEC's ticker list`,
        );
      } catch (err) {
        console.warn(
          `Could not download SEC's ticker list, retrying in ${Math.round(delayMs / 1000)} s:`,
          err instanceof Error ? err.message : err,
        );
        // unref() so a pending retry doesn't keep the process alive on shutdown.
        setTimeout(() => void attempt(Math.min(delayMs * 2, RETRY_MAX_DELAY_MS)), delayMs).unref();
      }
    };
    void attempt(RETRY_INITIAL_DELAY_MS);
  }

  /** Index the entries of SEC's company_tickers.json, in the file's order. */
  load(entries: TickerEntry[]): void {
    const byCik = new Map<string, Company>();
    for (const entry of entries) {
      const cik = String(entry.cik_str);
      const ticker = normalizeTicker(entry.ticker);
      if (!ticker) continue;
      const known = byCik.get(cik);
      if (known) known.tickers.push(ticker);
      else byCik.set(cik, { key: cik, name: entry.title.trim() || ticker, tickers: [ticker] });
    }

    const byTicker = new Map<string, Company>();
    const byName = new Map<string, Company>();
    const byCompactName = new Map<string, Company>();
    let maxNameWords = 0;

    for (const company of byCik.values()) {
      for (const ticker of company.tickers) {
        if (!byTicker.has(ticker)) byTicker.set(ticker, company);
      }
      const words = normalizeName(company.name);
      if (!words) continue;
      // Where two companies share a name, keep the first: SEC lists the largest first.
      const key = words.join(" ");
      if (!byName.has(key)) byName.set(key, company);
      const compact = words.join("");
      if (!byCompactName.has(compact)) byCompactName.set(compact, company);
      maxNameWords = Math.max(maxNameWords, words.length);
    }

    this.byTicker = byTicker;
    this.byName = byName;
    this.byCompactName = byCompactName;
    this._maxNameWords = maxNameWords;
    this._size = byCik.size;
  }

  findByTicker(ticker: string): Company | undefined {
    return this.byTicker.get(normalizeTicker(ticker));
  }

  /**
   * Look up a company by its full normalized, lower-case name words. Partial
   * names ("Goldman" for Goldman Sachs) don't match: first words like "Free",
   * "Long" and "America" also start ordinary phrases, so they caused false matches.
   */
  findByNameWords(words: string[]): Company | undefined {
    const exact = this.byName.get(words.join(" "));
    // Joining words across an "and" would read "R&D" as "rand", so don't.
    if (exact || words.includes("and")) return exact;
    return this.byCompactName.get(words.join(""));
  }

  /**
   * Resolve a company the user picked by hand: a ticker, else a name. An entry
   * that matches neither is kept as a ticker, so filtering still works for it
   * before the list loads, and the answer says if no facts are stored for it.
   */
  resolve(entry: string): Company {
    const text = entry.trim();
    const byTicker = this.findByTicker(text);
    if (byTicker) return byTicker;
    const words = normalizeName(text);
    const byName = words ? this.findByNameWords(words) : undefined;
    if (byName) return byName;
    const ticker = normalizeTicker(text);
    return { key: `ticker:${ticker}`, name: ticker, tickers: [ticker] };
  }
}

async function downloadTickers(userAgent: string): Promise<TickerEntry[]> {
  const response = await fetch(COMPANY_TICKERS_URL, {
    // SEC rejects requests without a User-Agent naming the app and a contact email.
    headers: { "User-Agent": userAgent, Accept: "application/json" },
    signal: AbortSignal.timeout(DOWNLOAD_TIMEOUT_MS),
  });
  if (!response.ok) throw new Error(`SEC responded with status ${response.status}`);

  // The file is an object keyed "0", "1", ... in SEC's order, not an array.
  const body: unknown = await response.json();
  if (typeof body !== "object" || body === null) throw new Error("Unexpected ticker list format");
  const entries = Object.values(body).filter(isTickerEntry);
  if (entries.length === 0) throw new Error("SEC's ticker list was empty");
  return entries;
}
