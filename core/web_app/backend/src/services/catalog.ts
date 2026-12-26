import { ChromaClient, type Metadata } from "chromadb";
import type { Config } from "../config.js";
import { chromaHttpError } from "./chromaErrors.js";

/** Added to the chunk collection's name. The ingestion worker's stores/catalog.py must match. */
const CATALOG_SUFFIX = "_catalog";
// The catalog changes only while the ingestion worker runs.
const CACHE_MS = 60_000;

/** The dates a set of records was filed on (YYYY-MM-DD), or null when there are none. */
interface FilingRange {
  firstFiled: string | null;
  lastFiled: string | null;
}

export interface CatalogSource {
  id: string;
  name: string;
  url: string;
  description: string;
}

/** What is stored about one company from one source. */
export interface CoveredCompany {
  sourceId: string;
  ticker: string;
  name: string;
  records: number;
  firstFiled: string;
  lastFiled: string;
}

/** Body of a successful `GET /api/sources` response. */
export interface Catalog extends FilingRange {
  sources: CatalogSource[];
  /** Sorted by name. */
  companies: CoveredCompany[];
  /** How many records are stored, across all companies. */
  records: number;
}

/** Reads what the ingestion worker recorded about the sources and companies it stored. */
export class CatalogStore {
  private readonly client: ChromaClient;
  private readonly collection: string;
  private cached: { catalog: Promise<Catalog>; expiresAt: number } | undefined;

  constructor(config: Config["chroma"]) {
    this.client = new ChromaClient({ host: config.host, port: config.port });
    this.collection = config.collection + CATALOG_SUFFIX;
  }

  /** The catalog, read from Chroma at most once a minute. A failed read isn't cached. */
  get(): Promise<Catalog> {
    if (this.cached && Date.now() < this.cached.expiresAt) return this.cached.catalog;

    const entry = { catalog: this.read(), expiresAt: Date.now() + CACHE_MS };
    this.cached = entry;
    entry.catalog.catch(() => {
      if (this.cached === entry) this.cached = undefined;
    });
    return entry.catalog;
  }

  private async read(): Promise<Catalog> {
    let metadatas: (Metadata | null)[];
    try {
      const collection = await this.client.getCollection({ name: this.collection });
      ({ metadatas } = await collection.get({ include: ["metadatas"] }));
    } catch (err) {
      throw chromaHttpError(err, this.collection);
    }
    return toCatalog(metadatas);
  }
}

function toCatalog(rows: (Metadata | null)[]): Catalog {
  const sources: CatalogSource[] = [];
  const companies: CoveredCompany[] = [];
  for (const row of rows) {
    if (row?.kind === "source") {
      sources.push({
        id: String(row.id),
        name: String(row.name),
        url: String(row.url),
        description: String(row.description),
      });
    } else if (row?.kind === "company") {
      companies.push({
        sourceId: String(row.source_id),
        ticker: String(row.ticker),
        name: String(row.name),
        records: Number(row.records),
        firstFiled: String(row.first_filed),
        lastFiled: String(row.last_filed),
      });
    }
  }
  sources.sort((a, b) => a.name.localeCompare(b.name));
  companies.sort((a, b) => a.name.localeCompare(b.name));

  let firstFiled: string | null = null;
  let lastFiled: string | null = null;
  let records = 0;
  for (const company of companies) {
    // ISO dates sort correctly as text.
    if (firstFiled === null || company.firstFiled < firstFiled) firstFiled = company.firstFiled;
    if (lastFiled === null || company.lastFiled > lastFiled) lastFiled = company.lastFiled;
    records += company.records;
  }
  return { sources, companies, records, firstFiled, lastFiled };
}
