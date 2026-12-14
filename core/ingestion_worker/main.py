import os
import sys
from dotenv import load_dotenv
import spacy
import torch
from sentence_transformers import SentenceTransformer
from google import genai
from google.genai import types
from tqdm import tqdm
from sources import HistoricalEdgarFetcher
from schemas import FinancialDocument, TokenizedContext, TextChunk, EmbeddingContext
from utils import chunk_tokenized_context
from stores import store_embeddings, fetch_stored_chunk, query_similar_chunks

EMBEDDING_MODEL_NAME = "all-MiniLM-L6-v2"
EMBEDDING_BATCH_SIZE = 64
# Subword tokens shared between consecutive chunks, so a fact that straddles a
# boundary is still fully contained in at least one chunk.
CHUNK_OVERLAP_SUBWORDS = 32

USER_QUESTION = "Describe Apple's financial data in plain english"
RETRIEVAL_TOP_K = 10

TARGET_COMPANIES = [
    ("AAPL", "320193"),  # Apple Inc.
    ("MSFT", "789019"),  # Microsoft Corp.
    ("GOOGL", "1652044"),  # Alphabet Inc.
    ("AMZN", "1018724"),  # Amazon.com Inc.
    ("NVDA", "1045810"),  # NVIDIA Corp.
    ("TSLA", "1318605"),  # Tesla Inc.
    ("META", "1326801"),  # Meta Platforms Inc.
    ("WMT", "104169"),  # Walmart Inc.
    ("JPM", "19617"),  # JPMorgan Chase & Co.
    ("PANW", "1327567"),  # Palo Alto Networks Inc.
]

PIPELINE_STAGES = 6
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


def main():
    # This automatically finds and loads the .env file
    load_dotenv()

    app_name = os.getenv("APP_NAME", "DefaultRAGProject/1.0")
    contact_email = os.getenv("SEC_CONTACT_EMAIL")

    if not contact_email:
        print("❌ SEC_CONTACT_EMAIL is missing from the .env file.")
        sys.exit(1)

    user_agent = f"{app_name} ({contact_email})"
    fetchers = [HistoricalEdgarFetcher(user_agent=user_agent)]
    documents: list[FinancialDocument] = []

    try:
        # ---------------------------------------------------------------- 1
        print_stage(1, "Fetch documents")
        print_detail("User-Agent", user_agent)

        for fetcher in fetchers:
            print(f"\n  {fetcher.__class__.__name__}")
            for ticker, cik in TARGET_COMPANIES:
                try:
                    fetched_docs = fetcher.fetch(ticker=ticker, cik=cik)
                    documents.extend(fetched_docs)
                    print_detail(ticker, f"{len(fetched_docs)} documents", indent=4)
                except Exception as e:
                    print(f"    ⚠️  {ticker}: skipped ({e})")

        content_size = sum(len(doc.content) for doc in documents)
        print(f"\n✅ Fetched {len(documents)} documents ({content_size / (1024 * 1024):.2f} MB)")

        # ---------------------------------------------------------------- 2
        print_stage(2, "Tokenize")
        nlp = spacy.load("en_core_web_sm")

        # Only the tokenizer is needed here. Running it directly skips the
        # tagger/parser/NER (much faster, no nlp.max_length limit on long docs).
        # The tokenizer is CPU-only, so spacy.prefer_gpu() would have no effect.
        tokenized_contexts: list[TokenizedContext] = []

        for doc in tqdm(documents, desc="  Tokenizing"):
            spacy_doc = nlp.tokenizer(doc.content)
            kept = [token for token in spacy_doc if not token.is_space]
            tokenized_contexts.append(
                TokenizedContext(
                    document=doc,
                    tokens=[token.text for token in kept],
                    token_offsets=[token.idx for token in kept],
                )
            )

        total_tokens = sum(len(tc.tokens) for tc in tokenized_contexts)
        print(f"✅ Tokenized {len(tokenized_contexts)} documents ({total_tokens:,} tokens)")

        # ---------------------------------------------------------------- 3
        print_stage(3, "Chunk and embed")
        embedding_model = SentenceTransformer(EMBEDDING_MODEL_NAME, token=os.getenv("HF_TOKEN"))

        device = f"GPU ({torch.cuda.get_device_name(0)})" if torch.cuda.is_available() else "CPU"
        print_detail("Model", EMBEDDING_MODEL_NAME)
        print_detail("Device", device)

        # Reserve room for the [CLS] and [SEP] tokens the model adds to every input.
        max_subwords = embedding_model.max_seq_length - 2

        chunked: list[tuple[TokenizedContext, TextChunk]] = []
        for tc in tqdm(tokenized_contexts, desc="  Chunking"):
            for chunk in chunk_tokenized_context(
                tc,
                embedding_model.tokenizer,
                max_subwords=max_subwords,
                overlap_subwords=CHUNK_OVERLAP_SUBWORDS,
            ):
                chunked.append((tc, chunk))

        # Encode all chunks in one batched call; far faster than one call per document.
        embeddings = embedding_model.encode(
            [chunk.text for _, chunk in chunked],
            batch_size=EMBEDDING_BATCH_SIZE,
            show_progress_bar=True,
        )

        embedding_contexts: list[EmbeddingContext] = [
            EmbeddingContext(
                tokenized_context=tokenized_context, chunk=chunk, embedding=embedding.tolist()
            )
            for (tokenized_context, chunk), embedding in zip(chunked, embeddings)
        ]

        first = embedding_contexts[0]
        print(
            f"✅ Embedded {len(embedding_contexts)} chunks from {len(tokenized_contexts)} documents"
        )
        print("\n  Sample chunk")
        print_detail("Text", preview(first.chunk.text), indent=4)
        print_detail("Dimensions", len(first.embedding), indent=4)
        print_detail("First values", [round(v, 4) for v in first.embedding[:5]], indent=4)

        # ---------------------------------------------------------------- 4
        print_stage(4, "Store in vector store")
        stored_count = store_embeddings(embedding_contexts)
        print(f"✅ Vector store holds {stored_count} chunks")

        sample = fetch_stored_chunk(first)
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

        # ---------------------------------------------------------------- 5
        # Retrieve: embed the question with the same model used for the chunks,
        # then pull the nearest chunks from the vector store.
        print_stage(5, "Retrieve")
        print_detail("Question", USER_QUESTION)
        question_embedding = embedding_model.encode(USER_QUESTION).tolist()
        retrieved = query_similar_chunks(question_embedding, top_k=RETRIEVAL_TOP_K)

        print(f"\n  Top {len(retrieved)} chunks (lower distance = more similar)")
        for rank, (chunk, distance) in enumerate(retrieved, start=1):
            meta = chunk.metadata
            print(
                f"    [{rank}] {distance:.3f}  {meta.get('ticker_symbol')} · "
                f"{meta.get('document_type')} · chunk {meta.get('chunk_index')}"
            )
            print(f"        {preview(chunk.text, 80)}")

        # ---------------------------------------------------------------- 6
        # Generate: answer the question grounded only in the retrieved chunks.
        print_stage(6, "Generate answer")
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
