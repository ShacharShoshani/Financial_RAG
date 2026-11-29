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

export interface Answer {
  answer: string;
  model: string;
  sources: Source[];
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

export class RagService {
  constructor(
    private readonly store: VectorStore,
    private readonly llm: GeminiClient,
    private readonly topK: number,
  ) {}

  /** Retrieve the chunks closest to the question and have the LLM answer from them alone. */
  async answer(question: string): Promise<Answer> {
    const embedding = await embed(question);
    const chunks = await this.store.querySimilar(embedding, this.topK);
    const answer = await this.llm.generate(buildPrompt(question, chunks));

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
    };
  }
}
