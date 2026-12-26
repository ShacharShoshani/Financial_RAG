"""Vector store persistence backed by a Chroma server.

The functions without a leading underscore are the public entry points. Their
signatures use project types only, so swapping the database means rewriting
this file, not main.py.
"""

import hashlib
import json
import os
from collections.abc import Iterator, Sequence

import chromadb
from chromadb.api import ClientAPI
from chromadb.api.models.Collection import Collection

from schemas import EmbeddingContext, FinancialDocument, StoredChunk, TextChunk

DEFAULT_COLLECTION = "financial_chunks"

# Chroma stores each embedding dimension as a 32-bit float, and integer metadata as 64-bit.
FLOAT32_BYTES = 4
INT64_BYTES = 8


def chunk_id(document: FinancialDocument, chunk: TextChunk) -> str:
    """The ID a chunk is stored under, the same on every run."""
    # The source guarantees document_id is unique per document, and chunk.index
    # is unique within a document, so together they identify a chunk.
    key = f"{document.document_id}|{chunk.index}"
    return hashlib.sha256(key.encode()).hexdigest()


def chunk_fingerprint(document: FinancialDocument, chunk: TextChunk, model_name: str) -> str:
    """Hash of everything that decides a chunk's stored record, to detect changes.

    The filing date is left out: each new filing repeats earlier figures, which
    moves their date but not their value, and storing them again would gain nothing.
    So the stored `publish_ts` is the filing date from when the value was last stored.
    """
    metadata = _document_metadata(document, chunk)
    del metadata["publish_ts"]
    content = json.dumps([model_name, chunk.text, metadata], sort_keys=True)
    return hashlib.sha256(content.encode()).hexdigest()


def collection_state() -> tuple[str, int]:
    """The collection's unique ID and how many chunks it holds.

    A deleted and recreated collection has a new ID, even under the same name.
    """
    collection = _get_collection(_connect())
    return str(collection.id), collection.count()


def existing_chunk_ids(chunk_ids: Sequence[str]) -> set[str]:
    """Which of these chunk IDs the collection holds."""
    client = _connect()
    collection = _get_collection(client)
    found: set[str] = set()
    for batch in _batches(client, chunk_ids):
        found.update(collection.get(ids=batch, include=[])["ids"])
    return found


def delete_chunks(chunk_ids: Sequence[str]) -> None:
    """Delete chunks by ID. IDs that aren't stored are ignored."""
    client = _connect()
    collection = _get_collection(client)
    for batch in _batches(client, chunk_ids):
        collection.delete(ids=batch)


def store_embeddings(contexts: list[EmbeddingContext]) -> int:
    """Upsert embedded chunks into the vector store.

    Re-running with the same chunks overwrites them instead of duplicating.
    Returns the total number of chunks the collection holds afterwards.
    """
    client = _connect()
    collection = _get_collection(client)

    batch_size = client.get_max_batch_size()
    for start in range(0, len(contexts), batch_size):
        batch = contexts[start : start + batch_size]
        collection.upsert(
            ids=[_chunk_id(ec) for ec in batch],
            embeddings=[ec.embedding for ec in batch],
            documents=[ec.chunk.text for ec in batch],
            metadatas=[_metadata(ec) for ec in batch],
        )

    return collection.count()


def payload_size_bytes(contexts: list[EmbeddingContext]) -> int:
    """Size of the data `store_embeddings` writes for these chunks, in bytes.

    Counts the record IDs, embeddings (as float32), document text and metadata
    keys and values (strings as UTF-8). Chroma's own overhead (the HNSW index,
    full-text index and SQLite pages) is not included; measure the server's data
    directory for that.
    """
    total = 0
    for ec in contexts:
        total += len(_chunk_id(ec).encode())
        total += len(ec.embedding) * FLOAT32_BYTES
        total += len(ec.chunk.text.encode())
        for key, value in _metadata(ec).items():
            total += len(key.encode())
            total += INT64_BYTES if isinstance(value, int) else len(value.encode())
    return total


def fetch_stored_chunk(chunk_id: str) -> StoredChunk | None:
    """Read back the stored record with this ID, or None if it isn't stored."""
    collection = _get_collection(_connect())
    result = collection.get(ids=[chunk_id], include=["documents", "metadatas", "embeddings"])

    if not result["ids"]:
        return None

    return StoredChunk(
        id=result["ids"][0],
        text=result["documents"][0],
        metadata=dict(result["metadatas"][0]),
        # Chroma returns embeddings as a numpy array.
        embedding=[float(v) for v in result["embeddings"][0]],
    )


def query_similar_chunks(
    query_embedding: list[float], top_k: int = 5, tickers: Sequence[str] = ()
) -> list[tuple[StoredChunk, float]]:
    """Return the top_k stored chunks nearest to the query embedding.

    With tickers, only those companies' chunks are searched, so other companies'
    facts can't crowd them out; with none, the whole collection is. Each result
    is paired with its cosine distance (lower is more similar), ordered from
    most to least similar.
    """
    collection = _get_collection(_connect())
    result = collection.query(
        query_embeddings=[query_embedding],
        n_results=top_k,
        where={"ticker_symbol": {"$in": list(tickers)}} if tickers else None,
        include=["documents", "metadatas", "embeddings", "distances"],
    )

    # Chroma returns one result list per query embedding; we sent just one.
    return [
        (
            StoredChunk(
                id=chunk_id,
                text=text,
                metadata=dict(metadata),
                embedding=[float(v) for v in embedding],
            ),
            float(distance),
        )
        for chunk_id, text, metadata, embedding, distance in zip(
            result["ids"][0],
            result["documents"][0],
            result["metadatas"][0],
            result["embeddings"][0],
            result["distances"][0],
        )
    ]


def _connect() -> ClientAPI:
    return chromadb.HttpClient(
        host=os.getenv("CHROMA_HOST", "localhost"),
        port=int(os.getenv("CHROMA_PORT", "8000")),
    )


def _get_collection(client: ClientAPI) -> Collection:
    return client.get_or_create_collection(
        name=os.getenv("CHROMA_COLLECTION", DEFAULT_COLLECTION),
        configuration={"hnsw": {"space": "cosine"}},
        # Vectors come precomputed from sentence-transformers; without this,
        # Chroma attaches its own default embedding function to the collection.
        embedding_function=None,
    )


def _batches(client: ClientAPI, chunk_ids: Sequence[str]) -> Iterator[list[str]]:
    batch_size = client.get_max_batch_size()
    for start in range(0, len(chunk_ids), batch_size):
        yield list(chunk_ids[start : start + batch_size])


def _chunk_id(ec: EmbeddingContext) -> str:
    return chunk_id(ec.tokenized_context.document, ec.chunk)


def _metadata(ec: EmbeddingContext) -> dict[str, str | int]:
    return _document_metadata(ec.tokenized_context.document, ec.chunk)


def _document_metadata(doc: FinancialDocument, chunk: TextChunk) -> dict[str, str | int]:
    # Chroma metadata values must be scalars, and its range filters ($gt, $lt)
    # only compare numbers, so the date is stored as a Unix timestamp.
    return {
        "document_id": doc.document_id,
        "ticker_symbol": doc.ticker_symbol,
        "document_type": doc.document_type,
        "title": doc.title,
        "description": doc.description,
        "publisher": doc.publisher,
        "source_url": str(doc.source_url),
        "publish_ts": int(doc.publish_date.timestamp()),
        "chunk_index": chunk.index,
        "token_start": chunk.token_start,
        "token_end": chunk.token_end,
    }
