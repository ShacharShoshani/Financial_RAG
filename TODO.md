# TODO: improving answer quality

A to-do list for improving the RAG assistant's answers, in priority order. Each item lists why it matters, what to do and how to tell it's done. The evidence comes from manual tests against the 30-day collection (1,056 companies, about 300,000 facts) with `RETRIEVAL_TOP_K=40` and `gemini-3.5-flash-lite`.

Two failure modes showed up in testing:

- **Missing data.** "What was Apple's revenue?" got "the excerpts do not contain this information". Apple isn't in the collection, because its last filing is older than the 30-day lookback window. The closest match retrieved was AppSoft Technologies (ASFT).
- **Missed retrieval.** A question asking for five NVIDIA metrics got four of them. The two quarterly R&D facts ranked 65th and 67th, outside the 40 excerpts sent to Gemini. **Fixed:** Gemini now splits each question into one search per company and metric, worded like the stored facts. The same kind of question gets all five metrics with K=10 per search. See "Question splitting" in the backend setup guide.

The default lookback window is now the current calendar quarter plus the full one before it (`DATA_LOOKBACK_QUARTERS=1`), about 90 to 180 days, so nearly every company that files on schedule has its latest report stored. The figures below were measured with the earlier default of 100 days. A run stored 5,121 of 6,971 companies and 1.73 million facts, about 5.8× the 30-day collection, including Apple's 461 facts from its 10-K filed 2026-11-03. It took about 2 h 07 m, and Chroma used about 4 GB of RAM and 8.2 GB of disk. With that collection, a third failure mode appeared:

- **Crowded-out company.** "Describe Apple's financial data in plain english" got "the excerpts do not contain any information regarding Apple". Apple's 461 facts are in the collection, but the question's vector matched "Information Technology and Data Processing" facts from banks, so all 40 excerpts came from other companies. The company name carries little weight among 1.7 million facts. **Fixed:** the backend now limits the search to the companies a question names, found by matching tickers and names or, failing that, by asking Gemini. See "Company detection" in the backend setup guide.

When the facts reached it, the model answered correctly: every number, citation and margin calculation in the NVIDIA answer was right.

## 1. Ingest narrative text from filings, on a short window

**Why:** The collection holds only numbers, so the assistant can answer "what was revenue" but never "why did revenue grow", "what risks does the company report" or "what did it announce this week". This step adds new kinds of questions rather than fixing current failures, and it's the most work.

**Scope:** less than a quarter of filings, stored in local Chroma. This tests extraction, chunking and retrieval while mistakes are cheap to re-run, and shows what the records look like before the storage code is rewritten for item 2. The full window waits for item 2, because local Chroma would need about 16 GB of memory for it.

Sources to cover:

- **10-K** (annual report): business description, risk factors, management's discussion and analysis (MD&A).
- **10-Q** (quarterly report): MD&A and risk factor updates.
- **8-K** (current report): event announcements such as earnings releases, acquisitions and executive changes.

Foreign companies listed in the US file the 20-F (annual report, the 10-K's equivalent) and the 6-K (a cover form for material published in their home country, playing the 8-K's role). Some Canadian companies file the 40-F instead of the 20-F. All of these are EDGAR filings, and all are in English. A 6-K attachment may be only an English summary of the home-country document, though.

### Fetcher design

Use one fetcher per data source, and one section extractor per group of similarly laid-out forms. Don't write one fetcher per form: download, rate limiting, lookback filtering and error handling are the same for every form, and six copies would need six fixes.

- **Numbers need no new fetcher.** `HistoricalEdgarFetcher` already reads the XBRL Company Facts. These include figures from 10-K, 10-Q, 20-F and 40-F filings, and IFRS filers are covered through `ifrs-full`.
- **Text gets one new `EdgarFilingTextFetcher`**, a `BaseFetcher` subclass in `core/ingestion_worker/sources/`:
  - **`_fetch_raw`, shared by all forms:**
    - read the company's filing list from EDGAR's submissions API (`https://data.sec.gov/submissions/CIK##########.json`)
    - filter by form type and the lookback window
    - download the main document and its attachments ("exhibits")
  - **`_preprocess`:** choose the section extractor for the filing's form type, and build `FinancialDocument`s with the form type, section and filing date as metadata.
- **The SEC's fair-access rules apply to every request.** EDGAR allows **at most 10 requests per second** per client. Clients that go over are temporarily blocked. Each request must also send a `User-Agent` header that identifies the app and a contact email, as `HistoricalEdgarFetcher` already does. This fetcher downloads a list plus several documents per company, unlike the existing fetcher's single bulk ZIP, so:
  - throttle all requests through one shared limiter, kept safely under 10 per second
  - retry `429` and `503` responses with backoff
  - cache downloaded filings in `.data/` so re-runs don't fetch them again

Section extractors (plain classes, not fetchers), grouped by layout:

| Group | Forms | How to extract |
|---|---|---|
| Periodic reports with numbered items | 10-K, 10-Q, 20-F | One extractor with an item map per form: 10-K Item 1A (risk factors) and Item 7 (MD&A); 10-Q Part I Item 2 (MD&A) and Part II Item 1A (risk factors); 20-F Item 3.D (risk factors) and Item 5 (operating and financial review) |
| Event reports and attachment-based filings | 8-K, 6-K, 40-F | One extractor that reads the attachments: 8-K items (such as 2.02, results of operations) plus Exhibit 99.1 press releases; 6-K has no items, only attachments; 40-F mostly wraps Canadian documents as attachments |

Supporting a new form then means adding an item-map entry, not a new class. A new fetcher is needed only when the source or access method changes: a news API, a foreign regulator's own filings site, or EDGAR's full-text search.

### Steps

- [ ] Build `EdgarFilingTextFetcher` with a shared request limiter under 10 per second, the required `User-Agent` header, retries with backoff, and a local cache.
- [ ] Add the periodic-report extractor, starting with the 10-K and 10-Q item maps. Add the 20-F map afterwards.
- [ ] Add the attachment extractor for 8-K, then 6-K and 40-F.
- [ ] Reuse the token-based chunker. Unlike the one-sentence facts, these passages are long and will be split, so check the overlap setting.
- [ ] Store the form type, section and filing date as metadata so citations can link to the filing.
- [ ] Add offline pytest tests with saved EDGAR responses (no network, no Chroma): one per extractor, plus a test that the limiter never goes over 10 requests per second.
- [ ] Run with `DATA_LOOKBACK_DAYS=7` first, then `30`. Keep `PRUNE_STALE_CHUNKS=false`, or the short window deletes nearly all the stored facts.
- [ ] Choose test companies whose 10-K or 10-Q falls inside the window. Few do between filing seasons: Apple's 10-K from 2026-11-03, for example, needs about 60 days in late December.
- [ ] Measure the chunks per filing, the metadata size and the average record size. Use them to replace the 500,000-chunk estimate in item 2.
- [ ] Watch how narrative passages and one-sentence facts compete in search. They may need separate collections or a filter by document type.

**Done when:** a "why" question about a company's latest results gets an answer from local Chroma that cites both narrative passages and facts, and the size of the full window has been re-estimated from the measurements.

## 2. Move storage to Amazon S3 Vectors

**Why:** Local Chroma holds the whole HNSW index in RAM, and the quarter-based lookback window stores up to 1.7× the facts of the 100-day run. Narrative text (item 1) adds an estimated 500,000 chunks. Hosted storage takes that memory off the laptop. It's also the first step towards running ingestion on Colab, which can't host a Chroma server between sessions.

**Decision:** Amazon S3 Vectors, the project's first AWS service. It has no server to run and was the cheapest option compared, at about $2 a month for one full upload and 5,000 searches. Its speed and search quality haven't been tested with this project. See [Vector storage options](docs/vector_storage_options/README.md) for the alternatives.

[Limits](https://docs.aws.amazon.com/AmazonS3/latest/userguide/s3-vectors-limitations.html) that affect the code, checked on 2026-12-27:

- **Writes:** up to 500 vectors and 20 MiB per request, and 2,500 vectors per second per index. At that rate, 2.95 million records take at least 20 minutes.
- **Metadata:** up to 50 keys per vector, of which up to 10 can be non-filterable. Each filterable text value can be up to 2 KB, so the chunk text must be non-filterable.
- **Filtering:** `$in` is supported, so the ticker filter can stay as it is.
- **Regions:** eight standard AWS regions in Europe, including Milan and Frankfurt, but not Tel Aviv.

Sizes to plan with. The fact count for `DATA_LOOKBACK_QUARTERS=1` was measured on 2026-12-25 and is near the window's yearly high. The memory and disk figures are scaled from the 100-day run:

| | 100-day run (measured) | `DATA_LOOKBACK_QUARTERS=1` | With narrative text |
|---|---|---|---|
| Records | 1.73 million | 2.95 million | 3.45 million |
| Raw data written, at about 2.4 KB per record | 3.8 GiB | 6.5 GiB | 7.6 GiB |
| Chroma memory at rest | 4 GB | about 7 GB | about 8 GB |
| Chroma memory while ingesting | nearly 8 GB | about 13 GB | about 16 GB |
| Chroma disk | 8.2 GB | about 14 GB | about 16 GB |
| Run time | 2 h 07 m | about 3 h 35 m | not estimated |

Narrative chunks are longer than facts, so the last column is a lower bound.

Steps:

- [ ] Set up AWS: a budget alert, a European region, and separate least-privilege IAM permissions for the worker (read and write) and the backend (read only).
- [ ] Create the vector bucket and index: 384 dimensions, cosine distance, chunk text as non-filterable metadata. Settle the metadata keys from item 1 first, because a non-filterable key can't be made filterable later.
- [ ] Compare a small index with local Chroma, using the same facts and questions: search speed, and result quality with the ticker filter. If it falls short, return to the storage comparison before rewriting more code.
- [x] Make ingestion resumable: a local manifest records which chunks are stored, and a re-run skips them. See "Skipping unchanged chunks" in the ingestion worker setup guide.
- [ ] Keep a copy of the manifest off the machine for Colab, whose local files disappear between sessions. A regular S3 bucket would do.
- [x] Delete facts that fall outside the lookback window, with `PRUNE_STALE_CHUNKS=true`. It's off by default, because a short test window would delete nearly everything.
- [ ] Worker: add an S3 Vectors store beside `core/ingestion_worker/stores/chroma.py` with the same public functions, and use it when it's configured, so local Chroma still works. Find a replacement for `collection_state()`, which uses Chroma's collection ID and chunk count.
- [ ] Backend: do the same in `core/web_app/backend/src/services/vectorStore.ts`, keeping `querySimilar` unchanged for its callers.
- [ ] Add the new variables to both `.env.example` files, both `config` readers and both setup guides. Keep AWS credentials out of the repository, and decide how the backend container gets them.
- [ ] Add offline pytest tests for the new store, with AWS calls mocked.
- [ ] Test with a short lookback first (`DATA_LOOKBACK_DAYS=7`). Check the write speed, the upload size and the bill, then run the full default window for facts and narrative text, ideally overnight.
- [ ] Re-run the NVIDIA test question and item 1's "why" question against S3 Vectors, and note the added latency per question.

**Done when:** the backend answers the NVIDIA test question from S3 Vectors with all five metrics, and a full ingestion of the default window, including narrative text, has completed into it with a known cost.

## 3. Try a stronger model on the free tier

**Why:** The model wasn't the bottleneck in testing. A stronger one may still help with longer calculations, comparisons across companies and, after item 1, long narrative passages. It comes last because those narrative questions are what will show a difference. `gemini-4-hydrogen` is the only Gemini 4 model with a free tier.

- [ ] Before testing, raise `ATTEMPT_TIMEOUT_MS` in `core/web_app/backend/src/services/llm.ts` (currently 30 s), because stronger models think longer before answering.
- [ ] Set `GEMINI_MODEL_NAME=gemini-4-hydrogen` and recreate the backend container.
- [ ] Ask the NVIDIA test question and a cross-company question on both models. Compare accuracy, citations and response time.
- [ ] Each model has its own free-tier limits, which may be lower. Check this model's row on AI Studio's rate-limit page.
- [ ] Free-tier requests may be used by Google to improve its products. That's fine for public SEC data, but don't send anything private.

**Done when:** you've decided, from side-by-side answers, which model is the default.

## Smaller follow-ups

- [ ] **Speed up Chroma writes.** Storing took 64% of the 100-day run: 353 chunks/s, against 1,029 chunks/s for embedding. Try larger upsert batches, and measure the change with the worker's throughput summary.
- [ ] **Add a distance cut-off.** Drop excerpts farther than a threshold instead of always sending K. In testing, useful NVIDIA facts were at 0.23–0.49 and the off-target Apple matches at 0.44–0.49, so calibrate it on more questions first. Those distances predate question splitting, whose searches are worded like the facts and match much more closely, so measure them again.
- [ ] **Log token usage.** Record Gemini's `usageMetadata` (input, output and thinking tokens) for each request, to see the real size of each question instead of estimating it.
- [ ] **Shorten the citation header.** The `[n] (TICKER, title)` line repeats most of the fact sentence. `[n]` alone would cut about a third of the prompt.
- [ ] **Give each Docker user their own rate limit.** nginx doesn't pass the client's address to the backend, so everyone using port 8080 shares one allowance of 100 requests per 15 minutes. Forward the address (`X-Forwarded-For`) in `core/web_app/frontend/nginx.conf`, and set Express's `trust proxy` in `core/web_app/backend/src/middleware/base.ts`. Port 3000 is also published, so trust only the nginx proxy: otherwise a client calling the backend directly could fake its address and avoid the limit. Then remove the limitation from the [architecture](docs/architecture/README.md) and [API](docs/api_specs/README.md) docs.
- [ ] **Return the rate-limit error as JSON.** Every other backend error is `{"error": "..."}`, but `429` is plain text, although the [backend guide](docs/setup_guides/backend.md) says all errors share that shape. Set the `message` option of `rateLimit` in `core/web_app/backend/src/middleware/base.ts` to an object with an `error` field. Then update `429` in the [API guide](docs/api_specs/README.md) and [`openapi.yaml`](docs/api_specs/openapi.yaml).
- [ ] **Fix word order in mixed RTL and LTR text in the chat UI.** A simple question in Hebrew looked right, but Gemini's answer, which mixed Hebrew with English, showed words in unexpected positions. The frontend doesn't set a text direction anywhere, so try `dir="auto"` on the message text and the input box first.
