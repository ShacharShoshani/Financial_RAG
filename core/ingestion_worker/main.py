import logging
import os
import sys
from datetime import date
from pathlib import Path
from time import perf_counter
from urllib.parse import urlparse

from dotenv import load_dotenv
import spacy

# torch logs this on every macOS run when sentence-transformers imports it; it
# concerns torch's distributed launcher, which the worker doesn't use.
logging.getLogger("torch.distributed.elastic.multiprocessing.redirects").setLevel(logging.ERROR)

from sentence_transformers import SentenceTransformer  # noqa: E402
from transformers.utils import logging as transformers_logging  # noqa: E402
from google import genai
from google.genai import types
from tqdm import tqdm
from sources import HistoricalEdgarFetcher
from schemas import (
    Company,
    DatasetStats,
    FinancialDocument,
    NetworkTransfer,
    TokenizedContext,
    EmbeddingContext,
)
from utils import (
    StepTimer,
    busiest_interface,
    chunk_tokenized_context,
    directory_size_bytes,
    filed_since_from_env,
    format_duration,
    format_size,
    interface_kind,
    link_speed_mbps,
    machine_summary,
    peak_memory_bytes,
    read_counters,
    total_memory_bytes,
    update_coverage,
)
from stores import (
    IngestionManifest,
    chunk_fingerprint,
    chunk_id,
    collection_state,
    compare_fingerprints,
    delete_chunks,
    delete_coverage,
    existing_chunk_ids,
    fetch_stored_chunk,
    load_coverage,
    payload_size_bytes,
    query_similar_chunks,
    save_coverage,
    save_source,
    store_embeddings,
)

EMBEDDING_MODEL_NAME = "all-MiniLM-L6-v2"
EMBEDDING_BATCH_SIZE = 64
# Subword tokens shared between consecutive chunks, so a fact that straddles a
# boundary is still fully contained in at least one chunk.
CHUNK_OVERLAP_SUBWORDS = 32

USER_QUESTION = "Describe Apple's financial data in plain english"
# The tickers USER_QUESTION names, so retrieval searches only those companies'
# facts and others can't crowd them out. Empty searches every company.
USER_QUESTION_TICKERS = ["AAPL"]
RETRIEVAL_TOP_K = 70

# The Chroma server's data directory (mounted by docker-compose.yml), measured to
# report storage use. Override with CHROMA_DATA_DIR when Chroma runs elsewhere.
DEFAULT_CHROMA_DATA_DIR = Path(__file__).resolve().parents[2] / "data" / "chroma_db"

PIPELINE_STAGES = 6
# How many ingested companies the summary lists by name.
COMPANY_SAMPLE_SIZE = 10
PREVIEW_CHARS = 100


def print_stage(number: int, title: str) -> None:
    """Print a banner marking the start of a pipeline stage."""
    rule = "=" * 60
    print(f"\n{rule}\n[{number}/{PIPELINE_STAGES}] {title}\n{rule}")


def print_detail(label: str, value: object, indent: int = 2) -> None:
    """Print an aligned `label: value` line under the current stage."""
    print(f"{' ' * indent}{label + ':':<16} {value}")


def preview(text: str, limit: int = PREVIEW_CHARS) -> str:
    """Shorten text to one line for display."""
    flat = " ".join(text.split())
    return flat if len(flat) <= limit else flat[:limit] + "..."


def tokenize(nlp: spacy.language.Language, doc: FinancialDocument) -> TokenizedContext:
    """Split a document into spaCy tokens, dropping whitespace tokens."""
    kept = [token for token in nlp.tokenizer(doc.content) if not token.is_space]
    return TokenizedContext(
        document=doc,
        tokens=[token.text for token in kept],
        token_offsets=[token.idx for token in kept],
    )


def describe_rate(num_bytes: int | None, seconds: float) -> str:
    """Average transfer rate in MB/s, or 'n/a' without a size or a duration."""
    if not num_bytes or seconds <= 0:
        return "n/a"
    return f"{num_bytes / (1024**2) / seconds:,.1f} MB/s"


def print_dataset_summary(dataset: DatasetStats) -> None:
    """Print how the bulk dataset got onto disk: network and disk needs for a new machine."""
    if dataset.downloaded:
        source = "downloaded and extracted this run"
    elif dataset.extracted:
        source = "extracted this run from an archive already on disk"
    else:
        source = "reused the copy already on disk"
    print_detail("Source", source, indent=4)

    archive = format_size(dataset.archive_bytes) if dataset.archive_bytes else "not on disk"
    print_detail("Archive", archive, indent=4)
    if dataset.downloaded:
        print_detail(
            "Download",
            f"{format_duration(dataset.download_seconds)} at "
            f"{describe_rate(dataset.archive_bytes, dataset.download_seconds)}",
            indent=4,
        )
    if dataset.extracted:
        print_detail(
            "Extraction",
            f"{format_duration(dataset.extract_seconds)} at "
            f"{describe_rate(dataset.extracted_bytes, dataset.extract_seconds)} written",
            indent=4,
        )
    print_detail(
        "Extracted",
        f"{format_size(dataset.extracted_bytes)} in {dataset.extracted_files:,} files",
        indent=4,
    )
    total_disk = dataset.extracted_bytes + (dataset.archive_bytes or 0)
    print_detail("Disk needed", f"{format_size(total_disk)} (archive + extracted)", indent=4)


def print_network_summary(
    transfers: list[NetworkTransfer],
    counters_before: dict[str, tuple[int, int]],
    counters_after: dict[str, tuple[int, int]],
) -> None:
    """Print the connection the run used: its interface, traffic and measured download speed."""
    traffic = busiest_interface(counters_before, counters_after)
    if traffic is None:
        print_detail("Interface", "no internet traffic measured", indent=4)
    else:
        kind = interface_kind(traffic.name)
        speed = link_speed_mbps(traffic.name)
        print_detail("Interface", f"{traffic.name} ({kind})" if kind else traffic.name, indent=4)
        print_detail(
            "Link speed",
            f"{speed:,} Mbit/s" if speed else "not reported by the OS",
            indent=4,
        )
        # Interface counters cover every program on the machine, including the
        # embedding model's download from Hugging Face on a first run.
        print_detail("Received", f"{format_size(traffic.bytes_received)} (whole machine)", indent=4)
        print_detail("Sent", f"{format_size(traffic.bytes_sent)} (whole machine)", indent=4)

    if not transfers:
        print_detail(
            "Downloads", "none: the dataset and ticker map were reused from disk", indent=4
        )
        return
    print("    Downloads by the pipeline:")
    for transfer in transfers:
        name = Path(urlparse(transfer.url).path).name
        rate = describe_rate(transfer.num_bytes, transfer.seconds)
        print(
            f"      {name}: {format_size(transfer.num_bytes)} in "
            f"{format_duration(transfer.seconds)} at {rate}, "
            f"latency {transfer.latency_seconds * 1000:,.0f} ms ({urlparse(transfer.url).netloc})"
        )


def print_ingestion_summary(
    dataset: DatasetStats,
    transfers: list[NetworkTransfer],
    counters_before: dict[str, tuple[int, int]],
    selected: int,
    ingested: list[Company],
    skipped: list[str],
    chunks: int,
    elapsed: float,
    timer: StepTimer,
    device: str,
) -> None:
    """Print which companies were ingested, how long it took and what limited the speed."""
    without_facts = selected - len(ingested) - len(skipped)
    print_detail(
        "Companies",
        f"{len(ingested):,} ingested of {selected:,} selected "
        f"({without_facts:,} with no facts in the window, {len(skipped):,} failed)",
    )
    print(f"\n  First {min(COMPANY_SAMPLE_SIZE, len(ingested))} companies")
    for company in ingested[:COMPANY_SAMPLE_SIZE]:
        print(f"    {company.ticker:<8} CIK {company.cik:<10} {company.name}")

    print("\n  Dataset")
    print_dataset_summary(dataset)

    print("\n  Network")
    print_network_summary(transfers, counters_before, read_counters())

    print("\n  Time")
    print(f"    {'Total:':<20} {format_duration(elapsed):>11}")
    # The step that takes the largest share is the one to speed up first:
    # embedding scales with a GPU, storing with Chroma's CPU and disk, and
    # fetching with disk reads and JSON parsing.
    # Steps that didn't run (e.g. the download, when the dataset was reused) are left out.
    steps = {name: max(seconds, 0.0) for name, seconds in timer.seconds.items() if seconds}
    for name, seconds in sorted(steps.items(), key=lambda item: -item[1]):
        share = seconds / elapsed if elapsed else 0.0
        print(f"    {name + ':':<20} {format_duration(seconds):>11}  {share:>4.0%}")
    # Progress bars, bookkeeping and the read-back check.
    other = max(elapsed - timer.total, 0.0)
    share = other / elapsed if elapsed else 0.0
    print(f"    {'Other' + ':':<20} {format_duration(other):>11}  {share:>4.0%}")

    print("\n  Throughput")
    print_detail("Overall", f"{chunks / elapsed:,.0f} chunks/s" if elapsed else "n/a", indent=4)
    for name in ("Embed", "Store"):
        seconds = timer.seconds.get(name, 0.0)
        rate = f"{chunks / seconds:,.0f} chunks/s" if seconds else "n/a"
        print_detail(name, rate, indent=4)

    print("\n  Machine")
    print_detail("System", machine_summary(), indent=4)
    print_detail("Embed device", device, indent=4)
    print_detail(
        "Peak memory",
        f"{format_size(peak_memory_bytes())} of {format_size(total_memory_bytes())}",
        indent=4,
    )


def main():
    # Hide transformers' "Loading weights" bar, shown on every run even when the
    # model is cached. Hugging Face download bars, for a first run, still show.
    transformers_logging.disable_progress_bar()

    # This automatically finds and loads the .env file
    load_dotenv()

    app_name = os.getenv("APP_NAME", "DefaultRAGProject/1.0")
    contact_email = os.getenv("SEC_CONTACT_EMAIL")

    if not contact_email:
        print("❌ SEC_CONTACT_EMAIL is missing from the .env file.")
        sys.exit(1)

    today = date.today()
    try:
        filed_since = filed_since_from_env(today)
    except (ValueError, OverflowError) as e:
        print(f"❌ Invalid lookback window: {e}")
        sys.exit(1)

    user_agent = f"{app_name} ({contact_email})"
    fetcher = HistoricalEdgarFetcher(user_agent=user_agent, filed_since=filed_since)

    ingest_start = perf_counter()
    timer = StepTimer()
    network_counters_before = read_counters()

    try:
        # ---------------------------------------------------------------- 1
        print_stage(1, "Select companies")
        print_detail("User-Agent", user_agent)
        print_detail(
            "Lookback", f"facts filed since {filed_since} ({(today - filed_since).days} days)"
        )

        with timer.step("Prepare dataset"):
            dataset = fetcher.prepare_dataset()
        # Report download and extraction as their own steps; what remains under
        # "Prepare dataset" is checking the files on disk.
        timer.add("Download dataset", dataset.download_seconds)
        timer.add("Extract dataset", dataset.extract_seconds)
        timer.add("Prepare dataset", -(dataset.download_seconds + dataset.extract_seconds))

        with timer.step("Select companies"):
            companies = fetcher.list_companies()
        print(f"✅ Found {len(companies):,} companies with a ticker and Company Facts data")

        # ---------------------------------------------------------------- 2
        # Each company goes through fetch -> tokenize -> chunk -> embed -> store
        # before the next one starts, so memory stays flat however many
        # companies the lookback window covers.
        print_stage(2, "Ingest (fetch, tokenize, chunk, embed, store)")

        # Only the spaCy tokenizer is used: it skips the tagger/parser/NER (much
        # faster, no nlp.max_length limit) and is CPU-only.
        with timer.step("Load models"):
            nlp = spacy.load("en_core_web_sm")
            embedding_model = SentenceTransformer(EMBEDDING_MODEL_NAME, token=os.getenv("HF_TOKEN"))
        # Reserve room for the [CLS] and [SEP] tokens the model adds to every input.
        max_subwords = embedding_model.max_seq_length - 2

        print_detail("Model", EMBEDDING_MODEL_NAME)
        device = str(embedding_model.device)
        print_detail("Device", device)

        chroma_data_dir = Path(os.getenv("CHROMA_DATA_DIR", DEFAULT_CHROMA_DATA_DIR))
        with timer.step("Measure disk"):
            disk_bytes_before = directory_size_bytes(chroma_data_dir)

        # Chunks the collection already holds unchanged are not embedded or stored again.
        collection_id, stored_count = collection_state()
        manifest = IngestionManifest.for_collection(collection_id)
        recorded_count = manifest.count()
        print_detail("Manifest", f"{recorded_count:,} chunks recorded as stored")
        # The collection lost chunks the manifest lists (for example, a restored
        # backup), so check each company's chunks instead of trusting the manifest.
        verify_manifest = stored_count < recorded_count
        if verify_manifest:
            print(
                f"⚠️  The collection holds only {stored_count:,} chunks. Checking which are "
                "missing, to store them again"
            )
        prune = os.getenv("PRUNE_STALE_CHUNKS", "").strip().lower() in {"1", "true", "yes"}

        # What the frontend's sources page shows, updated as each company is stored.
        save_source(fetcher.info)
        coverage = load_coverage(fetcher.info.id)
        if stored_count == 0 and coverage:
            # The chunks were deleted, so the catalog describes data that is gone.
            delete_coverage(list(coverage.values()))
            coverage = {}

        totals = {
            "documents": 0,
            "tokens": 0,
            "chunks": 0,
            "payload": 0,
            "new": 0,
            "changed": 0,
            "unchanged": 0,
            "stale": 0,
            "deleted": 0,
        }
        ingested: list[Company] = []
        skipped: list[str] = []
        first_id: str | None = None

        for company in tqdm(companies, desc="  Companies", unit="co"):
            try:
                with timer.step("Fetch and parse"):
                    documents = fetcher.fetch(ticker=company.ticker, cik=company.cik)

                with timer.step("Tokenize and chunk"):
                    tokenized_contexts = [tokenize(nlp, doc) for doc in documents]
                    chunked = [
                        (tc, chunk)
                        for tc in tokenized_contexts
                        for chunk in chunk_tokenized_context(
                            tc,
                            embedding_model.tokenizer,
                            max_subwords=max_subwords,
                            overlap_subwords=CHUNK_OVERLAP_SUBWORDS,
                        )
                    ]

                with timer.step("Compare"):
                    known = manifest.fingerprints(company.ticker)
                    if verify_manifest and known:
                        missing = known.keys() - existing_chunk_ids(list(known))
                        manifest.forget(company.ticker, missing)
                        known = {i: f for i, f in known.items() if i not in missing}
                    current = {
                        chunk_id(tc.document, chunk): chunk_fingerprint(
                            tc.document, chunk, EMBEDDING_MODEL_NAME
                        )
                        for tc, chunk in chunked
                    }
                    new, changed, stale = compare_fingerprints(known, current)
                    pending = new | changed
                    to_store = [
                        (tc, chunk)
                        for tc, chunk in chunked
                        if chunk_id(tc.document, chunk) in pending
                    ]

                embedding_contexts: list[EmbeddingContext] = []
                if to_store:
                    with timer.step("Embed"):
                        embeddings = embedding_model.encode(
                            [chunk.text for _, chunk in to_store], batch_size=EMBEDDING_BATCH_SIZE
                        )
                        embedding_contexts = [
                            EmbeddingContext(
                                tokenized_context=tc, chunk=chunk, embedding=embedding.tolist()
                            )
                            for (tc, chunk), embedding in zip(to_store, embeddings)
                        ]

                    with timer.step("Store"):
                        store_embeddings(embedding_contexts)
                        # Only now are they stored, so a failure above is retried next run.
                        manifest.record(company.ticker, pending)
                    # Counted here, so they're reported even if pruning fails below.
                    totals["new"] += len(new)
                    totals["changed"] += len(changed)
                    totals["chunks"] += len(embedding_contexts)
                    totals["payload"] += payload_size_bytes(embedding_contexts)

                if prune and stale:
                    with timer.step("Prune"):
                        delete_chunks(stale)
                        manifest.forget(company.ticker, stale)
                    totals["deleted"] += len(stale)

                with timer.step("Update catalog"):
                    previous = coverage.get(company.cik)
                    covered = update_coverage(
                        previous,
                        company,
                        fetcher.info.id,
                        documents,
                        records=len(current),
                        kept=0 if prune else len(stale),
                        pruning=prune,
                    )
                    if covered is None and previous is not None:
                        delete_coverage([previous])
                    elif covered is not None and covered != previous:
                        save_coverage(covered)
            except Exception as e:
                skipped.append(company.ticker)
                tqdm.write(f"    ⚠️  {company.ticker}: skipped ({e})")
                continue

            totals["stale"] += len(stale)
            if not documents:
                continue
            if first_id is None:
                first_id = next(iter(current))
            ingested.append(company)
            totals["documents"] += len(documents)
            totals["tokens"] += sum(len(tc.tokens) for tc in tokenized_contexts)
            totals["unchanged"] += len(current) - len(pending)

        manifest.close()
        _, stored_count = collection_state()

        # Printed before the early exit below: a run that finds no facts can still delete chunks.
        print_detail(
            "Records",
            f"{totals['new']:,} new, {totals['changed']:,} changed, "
            f"{totals['deleted']:,} deleted, {totals['unchanged']:,} unchanged",
        )
        if totals["stale"] and not prune:
            print(
                f"  {totals['stale']:,} stale chunks, outside this run's window: "
                "kept (set PRUNE_STALE_CHUNKS=true to delete them)"
            )

        if first_id is None:
            print(f"❌ No facts were filed since {filed_since}; nothing was stored.")
            sys.exit(1)

        print(
            f"✅ Ingested {len(ingested):,} companies: {totals['documents']:,} documents, "
            f"{totals['tokens']:,} tokens, {totals['chunks']:,} chunks stored"
        )
        if skipped:
            print(f"⚠️  Skipped {len(skipped)} companies after errors: {', '.join(skipped[:20])}")

        sample = fetch_stored_chunk(first_id)
        if sample is None:
            print("❌ Read-back check: sample chunk was not found in the vector store")
        else:
            print("\n  Read-back check")
            print_detail("Record ID", sample.id, indent=4)
            print_detail("Text", preview(sample.text), indent=4)
            print_detail("Dimensions", len(sample.embedding), indent=4)
            print("    Metadata:")
            for key, value in sample.metadata.items():
                print_detail(key, value, indent=6)

        # ---------------------------------------------------------------- 3
        print_stage(3, "Storage volume")
        print_detail("Chunks written", f"{totals['chunks']:,} (collection holds {stored_count:,})")
        # IDs, float32 vectors, text and metadata sent to Chroma, before its indexes.
        print_detail("Data written", format_size(totals["payload"]))
        if chroma_data_dir.is_dir():
            with timer.step("Measure disk"):
                disk_bytes_after = directory_size_bytes(chroma_data_dir)
            # Includes Chroma's HNSW and full-text indexes and SQLite overhead.
            print_detail("Disk growth", format_size(max(disk_bytes_after - disk_bytes_before, 0)))
            print_detail("Disk total", f"{format_size(disk_bytes_after)} in {chroma_data_dir}")
        else:
            print_detail("Disk usage", f"not measured ({chroma_data_dir} not found)")

        # ---------------------------------------------------------------- 4
        print_stage(4, "Ingestion summary")
        print_ingestion_summary(
            dataset=dataset,
            transfers=fetcher.transfers,
            counters_before=network_counters_before,
            selected=len(companies),
            ingested=ingested,
            skipped=skipped,
            chunks=totals["chunks"],
            elapsed=perf_counter() - ingest_start,
            timer=timer,
            device=device,
        )

        # ---------------------------------------------------------------- 5
        # Retrieve: embed the question with the same model used for the chunks,
        # then pull the nearest chunks from the vector store.
        print_stage(5, "Retrieve")
        print_detail("Question", USER_QUESTION)
        print_detail("Companies", ", ".join(USER_QUESTION_TICKERS) or "all")
        question_embedding = embedding_model.encode(USER_QUESTION).tolist()
        retrieved = query_similar_chunks(
            question_embedding, top_k=RETRIEVAL_TOP_K, tickers=USER_QUESTION_TICKERS
        )

        print(f"\n  Top {len(retrieved)} chunks (lower distance = more similar)")
        for rank, (chunk, distance) in enumerate(retrieved, start=1):
            meta = chunk.metadata
            print(
                f"    {f'[{rank}]':>4} {distance:.3f}  {meta.get('ticker_symbol')} · "
                f"{meta.get('document_type')} · chunk {meta.get('chunk_index')}"
            )
            print(f"        {preview(chunk.text, 80)}")

        # ---------------------------------------------------------------- 6
        # Generate: answer the question grounded only in the retrieved chunks.
        print_stage(6, "Generate answer")
        if not retrieved:
            # Asking Gemini with no excerpts would only spend a request on "no information".
            print(
                f"⚠️  Generation skipped: no facts are stored for {', '.join(USER_QUESTION_TICKERS)}. "
                "The company may not have filed within the lookback window."
            )
            return
        context_text = "\n\n".join(
            f"[{rank}] ({chunk.metadata.get('ticker_symbol')}, {chunk.metadata.get('title')})\n{chunk.text}"
            for rank, (chunk, _) in enumerate(retrieved, start=1)
        )
        prompt = (
            "Answer the question using only the SEC filing excerpts below. "
            "Cite the excerpt numbers you used, like [1]. If the excerpts do not "
            "contain enough information, say so.\n\n"
            f"Excerpts:\n{context_text}\n\n"
            f"Question: {USER_QUESTION}"
        )

        gemini_model_name = os.getenv("GEMINI_MODEL_NAME", "gemini-3.5-flash-lite")
        # Retry transient server errors (overload, rate limits) with exponential
        # backoff: waits of ~2s, 4s, 8s, 16s between the 5 attempts.
        gemini_client = genai.client.Client(
            api_key=os.getenv("GEMINI_API_KEY"),
            http_options=types.HttpOptions(
                retry_options=types.HttpRetryOptions(
                    attempts=5,
                    initial_delay=2.0,
                    max_delay=30.0,
                    http_status_codes=[429, 500, 502, 503, 504],
                )
            ),
        )
        print_detail("Model", gemini_model_name)
        print_detail("Prompt size", f"{len(prompt):,} chars, {len(retrieved)} excerpts")

        # Generation is the last stage, so a failure here shouldn't discard the
        # work already done: report it and finish instead of exiting with an error.
        try:
            response = gemini_client.models.generate_content(
                contents=prompt, model=gemini_model_name
            )
        except Exception as e:
            print(f"\n⚠️  Generation skipped: {e}")
        else:
            print(f"\n  Answer\n  {'-' * 6}")
            print("\n".join(f"  {line}" for line in (response.text or "").splitlines()))

    except Exception as e:
        print(f"\n❌ Pipeline failed: {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()
