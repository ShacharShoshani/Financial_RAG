import { detectCompanies } from "./companyDetection.js";
import type { Company, CompanyDirectory } from "./companyDirectory.js";
import { extractCompaniesWithLlm } from "./companyExtraction.js";
import { embed } from "./embedder.js";
import type { GeminiClient } from "./llm.js";
import { splitIntoSearches, type Search } from "./questionSearches.js";
import type { RetrievedChunk, VectorStore } from "./vectorStore.js";

export interface Source {
  /** The excerpt number the answer cites, like [1]. */
  rank: number;
  ticker: string | null;
  title: string | null;
  text: string;
  distance: number;
  sourceUrl: string | null;
}

/** A company the search was limited to. */
export interface SearchedCompany {
  /** The ticker the company's facts are stored under. */
  ticker: string;
  name: string;
  /** False when the collection holds no facts for the company. */
  hasFacts: boolean;
}

export interface Answer {
  answer: string;
  model: string;
  sources: Source[];
  /** The companies the search was limited to; empty when it searched every company. */
  companies: SearchedCompany[];
}

function describe(company: Company): string {
  const ticker = company.tickers[0];
  return ticker && ticker !== company.name ? `${company.name} (${ticker})` : company.name;
}

function listNames(companies: Company[]): string {
  const names = companies.map(describe);
  return names.length <= 2
    ? names.join(" and ")
    : `${names.slice(0, -1).join(", ")} and ${names.at(-1)}`;
}

/** Explain why a company has no facts, rather than letting Gemini answer from nothing. */
function noFactsNote(missing: Company[], allMissing: boolean): string {
  const note =
    `No facts are stored for ${listNames(missing)}. The ingestion worker stores only ` +
    "companies whose latest filing falls within its lookback window, or the ticker may be wrong.";
  return allMissing ? note : `${note} This answer covers only the other companies.`;
}

function stringField(chunk: RetrievedChunk, key: string): string | null {
  const value = chunk.metadata[key];
  return typeof value === "string" ? value : null;
}

/** Same grounding prompt the ingestion worker's answer stage uses. */
function buildPrompt(question: string, chunks: RetrievedChunk[]): string {
  const excerpts = chunks
    .map(
      (chunk, i) =>
        `[${i + 1}] (${stringField(chunk, "ticker_symbol")}, ${stringField(chunk, "title")})\n${chunk.text}`,
    )
    .join("\n\n");

  return (
    "Answer the question using only the SEC filing excerpts below. " +
    "Cite the excerpt numbers you used, like [1]. If the excerpts do not " +
    "contain enough information, say so.\n\n" +
    `Excerpts:\n${excerpts}\n\n` +
    `Question: ${question}`
  );
}

export interface RagOptions {
  /** The most chunks passed to Gemini per question, over all its searches. */
  topK: number;
  /** Chunks retrieved by each of the searches a question is split into. */
  topKPerSearch: number;
  /** Ask Gemini for the companies when matching finds none in a question. */
  companyLlmFallback: boolean;
}

/**
 * Merge the searches' results into at most `limit` chunks without duplicates.
 * Takes every search's best chunk, then every second best, and so on, so the
 * cap trims all searches evenly instead of dropping the metrics whose facts
 * happen to be farther from their query. Returns the closest chunks first.
 */
function mergeResults(results: RetrievedChunk[][], limit: number): RetrievedChunk[] {
  const merged = new Map<string, RetrievedChunk>();
  const depth = Math.max(0, ...results.map((chunks) => chunks.length));
  for (let rank = 0; rank < depth; rank++) {
    for (const chunks of results) {
      const chunk = chunks[rank];
      if (!chunk) continue;
      const seen = merged.get(chunk.id);
      if (seen ? chunk.distance < seen.distance : merged.size < limit) merged.set(chunk.id, chunk);
    }
  }
  return [...merged.values()].sort((a, b) => a.distance - b.distance);
}

export class RagService {
  constructor(
    private readonly store: VectorStore,
    private readonly llm: GeminiClient,
    private readonly companies: CompanyDirectory,
    private readonly options: RagOptions,
  ) {}

  /**
   * Retrieve the chunks closest to the question and have the LLM answer from
   * them alone. The search is limited to the companies the question names, or
   * to `tickers` when given, which replaces detection: an empty list searches
   * every company.
   */
  async answer(question: string, tickers?: readonly string[]): Promise<Answer> {
    const companies = tickers === undefined ? await this.detect(question) : this.resolve(tickers);
    const { chunks, covered } = await this.retrieve(question, companies);

    const searched: SearchedCompany[] = companies.map((company) => ({
      ticker: company.tickers[0] ?? company.name,
      name: company.name,
      hasFacts: covered.has(company.key),
    }));
    const missing = companies.filter((_, i) => !searched[i]?.hasFacts);

    // Nothing to ground an answer in: say so without spending a Gemini request.
    if (companies.length > 0 && chunks.length === 0) {
      return {
        answer: noFactsNote(missing, true),
        model: this.llm.modelName,
        sources: [],
        companies: searched,
      };
    }

    const generated = await this.llm.generate(buildPrompt(question, chunks));
    const answer =
      missing.length > 0 ? `${noFactsNote(missing, false)}\n\n${generated}` : generated;

    return {
      answer,
      model: this.llm.modelName,
      sources: chunks.map((chunk, i) => ({
        rank: i + 1,
        ticker: stringField(chunk, "ticker_symbol"),
        title: stringField(chunk, "title"),
        text: chunk.text,
        distance: chunk.distance,
        sourceUrl: stringField(chunk, "source_url"),
      })),
      companies: searched,
    };
  }

  /**
   * Run one small search per company and metric the question asks about, and
   * merge the results. `covered` holds the keys of the companies with facts.
   */
  private async retrieve(
    question: string,
    companies: Company[],
  ): Promise<{ chunks: RetrievedChunk[]; covered: Set<string> }> {
    const { topK, topKPerSearch } = this.options;
    const searches = await splitIntoSearches(question, companies, this.llm);
    // A search of every company needs more than a few chunks to compare them, so
    // those searches share the whole total instead.
    const unfilteredK = Math.max(topKPerSearch, Math.ceil(topK / Math.max(searches.length, 1)));
    const planned: Array<Search & { k: number }> = searches.map((search) => ({
      ...search,
      k: Math.min(search.company ? topKPerSearch : unfilteredK, topK),
    }));

    // Search with the question itself for any company the split left out, and
    // for everything if there was no split. One vector has to match all the
    // metrics then, so it gets a larger K: an equal share of the total.
    const wholeQuestionK = Math.ceil(topK / Math.max(companies.length, 1));
    const targets: Array<Company | null> = companies.length > 0 ? companies : [null];
    for (const company of targets) {
      if (searches.some((search) => search.company?.key === company?.key)) continue;
      planned.push({ query: question, company, k: wholeQuestionK });
    }

    const results = await Promise.all(
      planned.map(async ({ query, company, k }) =>
        this.store.querySimilar(await embed(query), k, company?.tickers),
      ),
    );
    const covered = new Set<string>();
    planned.forEach(({ company }, i) => {
      if (company && results[i]?.length) covered.add(company.key);
    });
    return { chunks: mergeResults(results, topK), covered };
  }

  /**
   * Find the companies a question names: by matching tickers and names first,
   * then, if that finds none, by asking Gemini, which also knows short names
   * such as "Ford" or "Goldman". Gemini is skipped until SEC's list has loaded,
   * since its tickers are checked against that list.
   */
  private async detect(question: string): Promise<Company[]> {
    const matched = detectCompanies(question, this.companies);
    if (matched.length > 0 || !this.options.companyLlmFallback || this.companies.size === 0) {
      return matched;
    }
    const extracted = await extractCompaniesWithLlm(question, this.llm, this.companies);
    if (extracted.length > 0) {
      console.log(
        `Gemini found companies matching missed: ${extracted.map((c) => c.tickers[0]).join(", ")}`,
      );
    }
    return extracted;
  }

  /** Resolve hand-picked tickers or names, dropping repeats of the same company. */
  private resolve(entries: readonly string[]): Company[] {
    const unique = new Map<string, Company>();
    for (const entry of entries) {
      const company = this.companies.resolve(entry);
      if (!unique.has(company.key)) unique.set(company.key, company);
    }
    return [...unique.values()];
  }
}
