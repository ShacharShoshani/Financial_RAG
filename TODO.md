# TODO: improving answer quality

A to-do list for improving the RAG assistant's answers, in priority order. Each item lists why it matters, what to do and how to tell it's done. The evidence comes from manual tests against the 30-day collection (1,056 companies, about 300,000 facts) with `RETRIEVAL_TOP_K=40` and `gemini-3.5-flash-lite`.

Two failure modes showed up in testing:

- **Missing data.** "What was Apple's revenue?" got "the excerpts do not contain this information". Apple isn't in the collection, because its last filing is older than the 30-day lookback window. The closest match retrieved was AppSoft Technologies (ASFT).
- **Missed retrieval.** A question asking for five NVIDIA metrics got four of them. The two quarterly R&D facts ranked 65th and 67th, outside the 40 excerpts sent to Gemini.

The default lookback window is now 100 days, a quarter plus the 10-Q/10-K filing deadline, so every company that files on schedule has its latest report stored. A run stores 5,121 of 6,971 companies and 1.73 million facts, about 5.8× the 30-day collection, including Apple's 461 facts from its 10-K filed 2026-11-03. It takes about 2 h 07 m, and Chroma uses about 4 GB of RAM and 8.2 GB of disk. With that collection, a third failure mode appeared:

- **Crowded-out company.** "Describe Apple's financial data in plain english" got "the excerpts do not contain any information regarding Apple". Apple's 461 facts are in the collection, but the question's vector matched "Information Technology and Data Processing" facts from banks, so all 40 excerpts came from other companies. The company name carries little weight among 1.7 million facts.

When the facts reached it, the model answered correctly: every number, citation and margin calculation in the NVIDIA answer was right.

## 1. Filter retrieval by the companies a question names

**Why:** With 1.7 million facts, similarity search alone lets other companies crowd out the one the user asked about (see "Crowded-out company" above). Restricting the Chroma query to the named company's `ticker_symbol` guarantees its facts are the ones ranked, and also stops wrong-company matches like AppSoft (ASFT) for Apple.

**Approach (hybrid):** detect the companies automatically, and show them in the chat UI as removable chips, such as "Searching: Apple Inc. (AAPL) ✕", so the user can fix a wrong match or add a company.

- [x] **Company list.** Have the backend download SEC's `company_tickers.json` (`https://www.sec.gov/files/company_tickers.json`, under 1 MB) on startup and keep the ticker, name and CIK of every company in memory. This keeps the backend independent of the worker. Details:
  - SEC requires a `User-Agent` with an app name and contact email. Add the backend's own `SEC_CONTACT_EMAIL` (and `APP_NAME`) in `config.ts`, `core/web_app/backend/.env.example` and the backend setup guide.
  - If the download fails, retry with backoff in the background. Don't block startup: until the list loads, answer questions unfiltered.
  - The list includes companies that weren't ingested. When a detected company has no facts in Chroma, say so in the answer instead of returning an empty or unrelated one.
- [x] **Detection.** In a new backend service, match the question against tickers and company names. Normalise SEC's formal names ("MICROSOFT CORP", "US BANCORP \DE\") by dropping suffixes such as Inc., Corp. and Co. Watch out for:
  - names that are everyday words (Apple, Target, Visa)
  - tickers that are common words (`A`, `IT`, `ON`, `ALL`): match these only in upper case or with a `$` prefix
  - several companies in one question ("Compare Apple and Microsoft")
- [x] **Fallback detection.** When matching finds no company, ask Gemini for the tickers the question names, as structured JSON (`{"tickers": [...]}`). Keep only tickers on SEC's list. Matching handles tickers and full names but misses partial names ("Ford" for Ford Motor, "Goldman" for Goldman Sachs), because matching first words caused false positives ("Free Cash Flow" found Free Flow USA). The fallback costs one more request per question that matching finds no company in, against the free tier's daily limit, so `COMPANY_LLM_FALLBACK=false` turns it off.
- [x] **Filtered search.** In `services/vectorStore.ts`, accept a list of tickers and pass `where: { ticker_symbol: { $in: tickers } }` to the Chroma query. With no tickers, search unfiltered as today.
- [x] **API.** Return the detected companies with each answer, and accept an optional list of tickers in the request that overrides detection.
- [x] **Frontend.** Show the companies as chips above the answer; removing or adding one re-asks the question with that list. Keep the backend calls in `messaging/`.
- [x] **Worker.** Apply the same filter to the worker's sample retrieval in `main.py`, so its check question about Apple retrieves Apple's facts.
- [x] Update the README and the setup guides with the new behaviour and any new environment variable.

**Test questions:** "Describe Apple's financial data in plain english", "What was AAPL's revenue?", "Compare Apple and Microsoft's operating income", and a question that names no company.

**Done when:** the first three answers cite only the named companies' facts, the chips show the right companies, and the last question still gets an unfiltered answer.

## 2. Re-tune `RETRIEVAL_TOP_K` after re-ingesting

**Why:** A longer window stores more periods per company, so more facts compete for the same K slots. On the 30-day data, K≈70 would have caught the missing R&D facts. Facts from other companies appeared from rank 98, so going past about 100 adds noise rather than coverage.

- [ ] Re-run the ranking check for the NVIDIA multi-metric question. Note the ranks of the quarterly R&D facts and the first rank that belongs to another company.
- [ ] Set `RETRIEVAL_TOP_K` in `core/web_app/backend/.env` to just above the rank of the last needed fact, probably 60–70, and keep it below the first other-company rank.
- [ ] Recreate the backend container: `docker compose up -d --force-recreate backend`.

**Test question:**

> How did NVIDIA's profitability change in its most recent quarter compared to the same quarter a year earlier? Compare revenue, gross profit, operating income, R&D expense and diluted EPS, and say whether its margins improved.

**Done when:** the answer covers all five metrics, each with a correct citation.

## 3. Split multi-part questions into one search per metric

**Why:** The question is embedded as one vector, so a question about five metrics matches none of them strongly. Searching "NVIDIA research and development expense for the quarter" on its own ranked the R&D facts 1st and 2nd, against 65th and 67th for the full question. This fixes the cause of missed retrieval, after which K can go back down.

- [ ] In `core/web_app/backend/src/services/rag.ts`, ask Gemini to break the question into short searches (company + metric + period), as structured JSON output.
- [ ] Embed and search each one with a small K (about 10), merge the results, remove duplicate IDs, and cap the total.
- [ ] Use the same grounding prompt for the merged facts.
- [ ] Keep in mind this costs one extra Gemini request per question, which counts against the free tier's daily request limit.

**Done when:** the NVIDIA test question gets all five metrics with K=10 per search.

## 4. Try a stronger model on the free tier

**Why:** The model wasn't the bottleneck in testing. A stronger one may still help with longer calculations, comparisons across companies and, after item 5, long narrative passages. `gemini-4-hydrogen` is the only Gemini 4 model with a free tier.

- [ ] Before testing, raise `ATTEMPT_TIMEOUT_MS` in `core/web_app/backend/src/services/llm.ts` (currently 30 s), because stronger models think longer before answering.
- [ ] Set `GEMINI_MODEL_NAME=gemini-4-hydrogen` and recreate the backend container.
- [ ] Ask the NVIDIA test question and a cross-company question on both models. Compare accuracy, citations and response time.
- [ ] Each model has its own free-tier limits, which may be lower. Check this model's row on AI Studio's rate-limit page.
- [ ] Free-tier requests may be used by Google to improve its products. That's fine for public SEC data, but don't send anything private.

**Done when:** you've decided, from side-by-side answers, which model is the default.

## 5. Ingest narrative text from filings

**Why:** The collection holds only numbers, so the assistant can answer "what was revenue" but never "why did revenue grow", "what risks does the company report" or "what did it announce this week". This step adds new kinds of questions rather than fixing current failures, and it's the most work.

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
- [ ] Estimate the collection's size before a full run, since narrative text is much larger than the facts.
- [ ] Watch how narrative passages and one-sentence facts compete in search. They may need separate collections or a filter by document type.

**Done when:** a "why" question about a company's latest results gets an answer that cites both narrative passages and facts.

## Smaller follow-ups

- [ ] **Speed up Chroma writes.** Storing took 64% of the 100-day run: 353 chunks/s, against 1,029 chunks/s for embedding. Try larger upsert batches, and measure the change with the worker's throughput summary.
- [ ] **Add a distance cut-off.** Drop excerpts farther than a threshold instead of always sending K. In testing, useful NVIDIA facts were at 0.23–0.49 and the off-target Apple matches at 0.44–0.49, so calibrate it on more questions first.
- [ ] **Log token usage.** Record Gemini's `usageMetadata` (input, output and thinking tokens) for each request, to see the real size of each question instead of estimating it.
- [ ] **Shorten the citation header.** The `[n] (TICKER, title)` line repeats most of the fact sentence. `[n]` alone would cut about a third of the prompt.
