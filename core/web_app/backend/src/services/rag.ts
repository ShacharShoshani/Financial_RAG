import { detectCompanies } from "./companyDetection.js";
import type { Company, CompanyDirectory } from "./companyDirectory.js";
import { extractCompaniesWithLlm } from "./companyExtraction.js";
import { embed } from "./embedder.js";
import type { GeminiClient } from "./llm.js";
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
  /** Chunks retrieved per question, split equally between the companies searched. */
  topK: number;
  /** Ask Gemini for the companies when matching finds none in a question. */
  companyLlmFallback: boolean;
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
    const embedding = await embed(question);

    // One search per company, splitting K between them, so a company with
    // closer-matching facts can't crowd another out of a comparison.
    const { topK } = this.options;
    const perCompany = companies.length > 0 ? Math.ceil(topK / companies.length) : topK;
    const results = await (companies.length > 0
      ? Promise.all(
          companies.map((company) =>
            this.store.querySimilar(embedding, perCompany, company.tickers),
          ),
        )
      : Promise.all([this.store.querySimilar(embedding, topK)]));
    const chunks = results.flat().sort((a, b) => a.distance - b.distance);

    const searched: SearchedCompany[] = companies.map((company, i) => ({
      ticker: company.tickers[0] ?? company.name,
      name: company.name,
      hasFacts: (results[i]?.length ?? 0) > 0,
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
