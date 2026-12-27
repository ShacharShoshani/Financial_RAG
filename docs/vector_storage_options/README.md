# Vector storage options

A comparison of hosted databases that could replace the local Chroma server, for item 2 of [TODO.md](../../TODO.md). Use it as a starting point for your own research: prices were checked on **2026-12-25** and change often, so confirm them on the provider's site before deciding.

**Decision (2026-12-27):** Amazon S3 Vectors, for the lowest cost and as the project's first AWS service. It hasn't been tested with this project yet. If its speed or search quality falls short, choose again from the alternatives below. No fallback has been chosen, but [a Vultr server is the recommended one](#recommended-fallback-vultr).

Chroma Cloud isn't an option: it [shut down](https://www.trychroma.com/cloud-wind-down) on 2026-12-22.

## Why local Chroma isn't enough in the long term

Local Chroma works for development and for short lookback windows, and it stays supported for both. It doesn't suit the full collection:

- **Memory grows with the collection.** Chroma keeps its whole search index in memory. The default window needs about 7 GB at rest and 13 GB while ingesting. Narrative text raises the peak to at least 16 GB, and a longer window raises it further.
- **It depends on one computer.** The assistant can answer only while that computer and its Chroma server are running, and the data has no backup unless you make one.
- **Other machines can't use it safely.** The local setup has no authentication or TLS, so a hosted backend shouldn't connect to it. Colab can't host it either, because its local files disappear between sessions.

## What the project needs

| | Value | Source |
|---|---|---|
| Records | 2.95 million | Counted from the EDGAR files with `DATA_LOOKBACK_QUARTERS=1` on 2026-12-25, near the yearly high |
| Dimensions | 384 (`all-MiniLM-L6-v2`), cosine distance | Embedding model |
| Record size | about 2.4 KB: vector, text, ID and metadata | Average of 119,322 facts |
| One full upload | 7.0 GB (6.5 GiB) | Records × record size |
| Chroma memory | about 7 GB at rest, 13 GB while ingesting | Scaled from the 100-day run |
| With narrative text | at least 3.45 million records, about 16 GB of memory at peak | Estimate |
| Filtering | By `ticker_symbol`, matching any of several values | `query_similar_chunks` in `stores/chroma.py` |

The monthly estimates below assume **one full upload and 5,000 searches a month**, in US dollars, before VAT. A question can use several searches, because the backend runs one per company and metric.

## Pay-per-use services

| Service | Website | Type | Write price | Read price | Base fee / month | Estimate / month | Region in or near Israel |
|---|---|---|---|---|---|---|---|
| Amazon S3 Vectors | [aws.amazon.com](https://aws.amazon.com/s3/features/vectors/) | Serverless vector storage | $0.20/GB | $2.50 per 1M queries, plus up to $0.004/TB scanned | None found | **about $2** | Not in Israel. Nearest: Milan |
| turbopuffer | [turbopuffer.com](https://turbopuffer.com) | Serverless vector and text search | Up to $2/GB | Up to $1/PB scanned | $16 minimum | **about $16** | Not in Israel. Nearest in Europe: Frankfurt |
| Zilliz Cloud | [zilliz.com](https://zilliz.com) | Managed Milvus, serverless | About $1/GB, plus $4 per 1M upserted records | From $24 per 1M queries | $0 | **$7–19 + storage** (storage price not found) | Not in Israel. Nearest: Frankfurt |
| Weaviate Cloud | [weaviate.io](https://weaviate.io) | Managed Weaviate | Not charged | Not charged | $45 minimum | **about $45** | Not confirmed |
| Pinecone | [pinecone.io](https://www.pinecone.io) | Serverless vector database | $4–4.50 per 1M KB. Overwriting costs about double | $16–18 per 1M read units, about 7 units per search | $50 minimum | **$50–66** | Not in Israel. Nearest: Frankfurt |

## Fixed-rent services

These don't charge per read or write. "Server running Chroma" means renting a machine, and installing, securing and backing it up yourself.

| Service | Website | Type | Estimate / month | Region in or near Israel |
|---|---|---|---|---|
| Vultr, 16 GB | [vultr.com](https://www.vultr.com) | Server running Chroma | **$80**, disk included | **Tel Aviv** |
| AWS EC2 `r6g.large`, 16 GB | [aws.amazon.com](https://aws.amazon.com/ec2/) | Server running Chroma | **$86 + disk** | **Tel Aviv** (`il-central-1`) |
| Azure `E2as_v5`, 16 GB | [azure.microsoft.com](https://azure.microsoft.com/en-us/products/virtual-machines) | Server running Chroma | **$102 + disk** | **Israel Central** |
| AWS RDS `db.t4g.large`, 8 GB | [aws.amazon.com](https://aws.amazon.com/rds/postgresql/) | Managed PostgreSQL with [pgvector](https://github.com/pgvector/pgvector) | **about $112** with 40 GB of disk | **Tel Aviv** (`il-central-1`) |
| Hetzner, 16 GB | [hetzner.com](https://www.hetzner.com/cloud) | Server running Chroma | **about €16–21** (third-party figure) | Not in Israel. Germany or Finland |
| Qdrant Cloud | [qdrant.tech](https://qdrant.tech) | Managed Qdrant | No public price list. Needs about 8 GB of memory, or less with compression | Not confirmed |
| MongoDB Atlas | [mongodb.com](https://www.mongodb.com/products/platform/atlas-vector-search) | Document database with vector search | From $57 for 2 GB. Probably needs 8 GB (price not found) | **Tel Aviv** (`il-central-1`) |

## How the estimates were calculated

Replace the numbers to test other volumes.

| Service | Calculation |
|---|---|
| Amazon S3 Vectors | Upload 6.5 GiB × $0.20 = $1.31. Storage 6.5 × $0.06 = $0.39. Searches: about $0.09 |
| turbopuffer | Upload 7.0 GB × $2 = $14 before batch discounts. Storage 7.0 × $0.33 = $2.31. Searches: about $0.04 |
| Zilliz Cloud | Insert 2.95M × 0.59 vCU × $4 per 1M = $7. Upsert adds 1 vCU per record, so $19. Searches: at least $0.12. Bulk import is free |
| Weaviate Cloud | 2.95M × 384 dimensions × $0.00465 per 1M = $5.27. Storage 6.5 × $0.12 = $0.78. The $45 minimum applies |
| Pinecone | Upload 7.0M units × $4–4.50 = $28–32, or $56–63 when overwriting. Storage 7.0 × $0.33 = $2.31. Searches: about $0.60. The $50 minimum applies. Import from object storage costs $0.25/GB instead |
| Rented servers and RDS | Hourly price × 730 hours. RDS: $0.145 × 730 + 40 GB × $0.153 |

## Trade-offs

| Option | For | Against |
|---|---|---|
| Amazon S3 Vectors | Cheapest, no server to run, grows with narrative text | `stores/chroma.py` and `vectorStore.ts` need rewriting. Speed and search quality are untested here |
| turbopuffer, Zilliz, Weaviate, Pinecone | No server to run, built for vector search | Same rewrite, at a higher cost |
| Server running Chroma | Fewest code changes, and uploads cost nothing extra | You maintain it. Needs authentication and TLS. 16 GB may be too small once narrative text is added |
| PostgreSQL with pgvector | Managed, in Israel, and also stores ordinary tables | Same rewrite. 8 GB is a tight fit for the index |

## Recommended fallback: Vultr

This is a recommendation, not a decision. If S3 Vectors falls short, compare it with the other options again, using what the test showed.

**Why Vultr:**

- **Least code to change.** It runs the same Chroma server, so `stores/chroma.py` and `vectorStore.ts` need only connection changes for authentication and TLS, not a rewrite.
- **Known search behaviour.** Search results and the ticker filter should work as they do locally, which matters if S3 Vectors was rejected for search quality.
- **Predictable cost.** The rent is $80 a month with disk included, however many uploads and searches you run. It's the cheapest of the priced servers in Israel: AWS EC2 and Azure cost more, before adding a disk.
- **Close to home.** It has a Tel Aviv region.

**What to weigh against it:**

- It costs about 40 times the S3 Vectors estimate.
- You install, secure, update and back up the server yourself.
- 16 GB may be too small once narrative text is added, and a larger server costs more.
- Hetzner may be much cheaper for the same setup (about €16–21), in Germany or Finland. That price is from a third party, so check it first. If it holds and you don't need the data in Israel, Hetzner could be the better choice.

If you'd rather not run a server, look at the managed services instead. They need the same kind of rewrite as S3 Vectors.

## Region preference

**Prefer Israel or Europe, but don't treat it as a strict limit.** Compare options in this order: monthly cost, how much code must change, search quality with the ticker filter, and then region as the tie-breaker.

- **Israel or Europe makes little difference.** A European region typically adds 40–70 ms per round trip (a general figure, not measured here), while generating the answer takes much longer.
- **Accept the US only for a clear benefit**, such as a much lower price. It typically adds 130–200 ms per round trip.
- **Rule out more distant regions**, such as Asia-Pacific or South America.
- **Choose the region when creating the database.** Some services default to the US, and moving later can mean uploading everything again.
- **Host the backend in the same region as the storage**, if it moves off the local machine. That keeps searches fast and usually avoids data transfer fees.

This becomes a strict limit only if the project later stores private or customer data with legal location rules. Today it stores public SEC filings.

## Still to confirm

- [ ] **Amazon S3 Vectors:** search speed and result quality with a ticker filter, compared with local Chroma.
- [ ] **Every option:** the price in the region you'd use. Some rates above are general or US prices.
- [ ] **turbopuffer:** exact rates. Its pricing page lists them as "up to" amounts.
- [ ] **Zilliz Cloud:** the serverless storage price, and the real read cost for this collection size.
- [ ] **Weaviate Cloud:** the regions available on the $45 plan.
- [ ] **Qdrant Cloud:** price and regions, from its [calculator](https://cloud.qdrant.io/calculator) and the cluster creation page. Third-party estimates for 8 GB range from about $120 to $456 a month.
- [ ] **MongoDB Atlas:** the price of an 8 GB cluster in Tel Aviv, and whether vector search adds to it.
- [ ] **AWS RDS:** that pgvector is offered in Tel Aviv. AWS said in 2023 that it was available in all regions.
- [ ] **Hetzner:** the current price and availability on its own site.
- [ ] **AWS EC2 and Azure:** the price of the disk.
- [ ] **Google Cloud:** not priced yet. It has a Tel Aviv region (`me-west1`).

For each option you consider seriously, also check: free credits, backups, limits on records per write, price at 3.45 million records or more, and how to export the data if the service closes.

## Sources

| Service | Prices | Regions and limits |
|---|---|---|
| Amazon S3 Vectors | [Pricing](https://aws.amazon.com/s3/pricing/) | [Regions](https://docs.aws.amazon.com/AmazonS3/latest/userguide/s3-vectors-regions-quotas.html), [limits](https://docs.aws.amazon.com/AmazonS3/latest/userguide/s3-vectors-limitations.html) |
| turbopuffer | [Pricing](https://turbopuffer.com/pricing) | [Regions](https://turbopuffer.com/docs/regions) |
| Zilliz Cloud | [Pricing](https://zilliz.com/pricing), [serverless costs](https://docs.zilliz.com/docs/serverless-cluster-cost) | [Regions](https://docs.zilliz.com/docs/cloud-providers-and-regions), [limits](https://docs.zilliz.com/docs/limits) |
| Weaviate Cloud | [Pricing](https://weaviate.io/pricing) | [Creating a cluster](https://docs.weaviate.io/cloud/manage-clusters/create) |
| Pinecone | [Pricing](https://www.pinecone.io/pricing/), [how costs work](https://docs.pinecone.io/guides/manage-cost/understanding-cost) | [Regions](https://docs.pinecone.io/guides/indexes/index-configuration.md) |
| Vultr | [Pricing](https://www.vultr.com/pricing/), [price feed](https://api.vultr.com/v2/plans?per_page=500) | Tel Aviv is `tlv` in the price feed |
| AWS EC2 | [Pricing](https://aws.amazon.com/ec2/pricing/on-demand/), [calculator](https://calculator.aws) | Choose Israel (Tel Aviv) on the pricing page |
| Azure | [Pricing](https://azure.microsoft.com/en-us/pricing/details/virtual-machines/linux/) | Choose Israel Central on the pricing page |
| AWS RDS | [Pricing](https://aws.amazon.com/rds/postgresql/pricing/) | [pgvector announcement, 2023](https://aws.amazon.com/about-aws/whats-new/2023/05/amazon-rds-postgresql-pgvector-ml-model-integration/) |
| Hetzner | [Third-party price summary](https://www.bitdoze.com/hetzner-cloud-cost-optimized-plans/) | [Cloud servers](https://www.hetzner.com/cloud) |
| Qdrant Cloud | [Plans](https://qdrant.tech/pricing/), [calculator](https://cloud.qdrant.io/calculator) | [Memory sizing](https://qdrant.tech/documentation/guides/capacity-planning/) |
| MongoDB Atlas | [Pricing](https://www.mongodb.com/pricing) | [AWS regions](https://www.mongodb.com/docs/atlas/reference/amazon-aws/) |
