import { ChromaClient, type Collection, type Metadata, type Where } from "chromadb";
import type { Config } from "../config.js";
import { chromaHttpError } from "./chromaErrors.js";

export interface RetrievedChunk {
  id: string;
  text: string;
  metadata: Metadata;
  /** Cosine distance to the query: lower is more similar. */
  distance: number;
}

export class VectorStore {
  private readonly client: ChromaClient;
  private collection: Promise<Collection> | undefined;

  constructor(private readonly config: Config["chroma"]) {
    this.client = new ChromaClient({ host: config.host, port: config.port });
  }

  /**
   * Return the topK stored chunks nearest to the query embedding, most similar
   * first. With tickers, only chunks of those companies are searched; with none,
   * the whole collection is.
   */
  async querySimilar(
    embedding: number[],
    topK: number,
    tickers: readonly string[] = [],
  ): Promise<RetrievedChunk[]> {
    const where: Where | undefined =
      tickers.length > 0 ? { ticker_symbol: { $in: [...tickers] } } : undefined;
    let result;
    try {
      const collection = await this.getCollection();
      result = await collection.query({
        queryEmbeddings: [embedding],
        nResults: topK,
        include: ["documents", "metadatas", "distances"],
        ...(where && { where }),
      });
    } catch (err) {
      throw chromaHttpError(err, this.config.collection);
    }

    // Chroma returns one result list per query embedding; we sent just one.
    const ids = result.ids[0] ?? [];
    const documents = result.documents[0] ?? [];
    const metadatas = result.metadatas[0] ?? [];
    const distances = result.distances[0] ?? [];

    return ids.map((id, i) => ({
      id,
      text: documents[i] ?? "",
      metadata: { ...metadatas[i] },
      distance: distances[i] ?? Number.NaN,
    }));
  }

  private getCollection(): Promise<Collection> {
    // The ingestion worker creates and owns the collection; the backend only reads it.
    // Queries pass precomputed vectors, so the collection needs no embedding function.
    this.collection ??= this.client
      .getCollection({ name: this.config.collection })
      .catch((err: unknown) => {
        this.collection = undefined;
        throw err;
      });
    return this.collection;
  }
}
