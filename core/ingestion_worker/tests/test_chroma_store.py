from datetime import datetime, timezone

import pytest

from schemas import EmbeddingContext, FinancialDocument, TextChunk, TokenizedContext
from stores import chroma


class FakeCollection:
    def __init__(self):
        self.id = "11111111-2222-3333-4444-555555555555"
        self.points: dict[str, dict] = {}
        self.upsert_calls = 0
        self.last_where: dict | None = None

    def upsert(self, *, ids, embeddings, documents, metadatas):
        self.upsert_calls += 1
        for id_, embedding, document, metadata in zip(ids, embeddings, documents, metadatas):
            self.points[id_] = {"embedding": embedding, "document": document, "metadata": metadata}

    def count(self) -> int:
        return len(self.points)

    def query(self, *, query_embeddings, n_results, where=None, include):
        # Supports only the {"ticker_symbol": {"$in": [...]}} filter the store sends.
        self.last_where = where
        allowed = where["ticker_symbol"]["$in"] if where else None
        query = query_embeddings[0]
        scored = sorted(
            (sum((a - b) ** 2 for a, b in zip(point["embedding"], query)), id_)
            for id_, point in self.points.items()
            if allowed is None or point["metadata"]["ticker_symbol"] in allowed
        )[:n_results]
        ids = [id_ for _, id_ in scored]
        return {
            "ids": [ids],
            "documents": [[self.points[i]["document"] for i in ids]],
            "metadatas": [[self.points[i]["metadata"] for i in ids]],
            "embeddings": [[self.points[i]["embedding"] for i in ids]],
            "distances": [[distance for distance, _ in scored]],
        }

    def delete(self, *, ids):
        for id_ in ids:
            self.points.pop(id_, None)

    def get(self, *, ids, include):
        found = [i for i in ids if i in self.points]
        return {
            "ids": found,
            "documents": [self.points[i]["document"] for i in found],
            "metadatas": [self.points[i]["metadata"] for i in found],
            "embeddings": [self.points[i]["embedding"] for i in found],
        }


class FakeClient:
    def __init__(self, max_batch_size: int = 100):
        self.collection = FakeCollection()
        self.max_batch_size = max_batch_size
        self.collection_kwargs: dict = {}

    def get_or_create_collection(self, **kwargs):
        self.collection_kwargs = kwargs
        return self.collection

    def get_max_batch_size(self) -> int:
        return self.max_batch_size


def make_context(
    document_id: str = "edgar:AAPL:us-gaap:Revenues:USD::2025-09-27:0000320193-25-000079",
    chunk_index: int = 0,
    ticker: str = "AAPL",
    embedding: list[float] | None = None,
) -> EmbeddingContext:
    document = FinancialDocument(
        document_id=document_id,
        title=f"{ticker} Revenues as of 2025-09-27",
        content="Revenue was 100.",
        ticker_symbol=ticker,
        document_type="historical_company_facts",
        publish_date=datetime(2026, 1, 1, tzinfo=timezone.utc),
        publisher="SEC EDGAR",
        source_url="https://example.com/companyfacts.zip",
    )
    tokens = ["Revenue", "was", "100."]
    return EmbeddingContext(
        tokenized_context=TokenizedContext(
            document=document, tokens=tokens, token_offsets=[0, 8, 12]
        ),
        chunk=TextChunk(index=chunk_index, text="Revenue was 100.", token_start=0, token_end=3),
        embedding=embedding or [0.1, 0.2, 0.3],
    )


@pytest.fixture
def fake_client(monkeypatch) -> FakeClient:
    client = FakeClient()
    monkeypatch.setattr(chroma, "_connect", lambda: client)
    return client


def test_chunk_id_is_stable_and_distinguishes_chunks():
    assert chroma._chunk_id(make_context()) == chroma._chunk_id(make_context())
    assert chroma._chunk_id(make_context(chunk_index=0)) != chroma._chunk_id(
        make_context(chunk_index=1)
    )
    assert chroma._chunk_id(make_context(document_id="A")) != chroma._chunk_id(
        make_context(document_id="B")
    )


def test_chunk_id_ignores_title_and_date():
    # Two different facts can share a title and filed date; only document_id decides identity.
    a, b = make_context(document_id="A"), make_context(document_id="B")
    assert a.tokenized_context.document.title == b.tokenized_context.document.title
    assert chroma._chunk_id(a) != chroma._chunk_id(b)


def test_metadata_values_are_chroma_scalars():
    metadata = chroma._metadata(make_context())
    assert all(isinstance(v, (str, int, float, bool)) for v in metadata.values())
    assert metadata["publish_ts"] == int(datetime(2026, 1, 1, tzinfo=timezone.utc).timestamp())
    assert metadata["source_url"] == "https://example.com/companyfacts.zip"


def test_store_embeddings_upserts_and_returns_count(fake_client):
    contexts = [make_context(chunk_index=i) for i in range(3)]

    assert chroma.store_embeddings(contexts) == 3
    point = fake_client.collection.points[chroma._chunk_id(contexts[0])]
    assert point["embedding"] == [0.1, 0.2, 0.3]
    assert point["document"] == "Revenue was 100."
    assert fake_client.collection_kwargs["embedding_function"] is None


def test_store_embeddings_is_idempotent(fake_client):
    contexts = [make_context(chunk_index=i) for i in range(3)]

    chroma.store_embeddings(contexts)
    assert chroma.store_embeddings(contexts) == 3


def test_store_embeddings_respects_max_batch_size(fake_client):
    fake_client.max_batch_size = 2

    chroma.store_embeddings([make_context(chunk_index=i) for i in range(5)])
    assert fake_client.collection.upsert_calls == 3


def test_fetch_stored_chunk_returns_stored_record(fake_client):
    context = make_context()
    chroma.store_embeddings([context])

    record = chroma.fetch_stored_chunk(chroma._chunk_id(context))
    assert record is not None
    assert record.id == chroma._chunk_id(context)
    assert record.text == "Revenue was 100."
    assert record.metadata["ticker_symbol"] == "AAPL"
    assert record.embedding == [0.1, 0.2, 0.3]


def test_fetch_stored_chunk_returns_none_when_missing(fake_client):
    assert chroma.fetch_stored_chunk(chroma._chunk_id(make_context())) is None


def test_payload_size_counts_id_vector_text_and_metadata():
    ec = make_context()
    metadata = chroma._metadata(ec)
    expected = (
        len(chroma._chunk_id(ec))
        + 3 * chroma.FLOAT32_BYTES
        + len("Revenue was 100.")
        + sum(len(key) for key in metadata)
        + sum(
            chroma.INT64_BYTES if isinstance(value, int) else len(value.encode())
            for value in metadata.values()
        )
    )
    assert chroma.payload_size_bytes([ec]) == expected


def test_payload_size_adds_up_across_chunks():
    one = chroma.payload_size_bytes([make_context()])
    assert chroma.payload_size_bytes([make_context(), make_context(chunk_index=1)]) == 2 * one
    assert chroma.payload_size_bytes([]) == 0


def store_two_companies() -> None:
    # The other company's chunk sits closer to the query, as when it crowds Apple out.
    chroma.store_embeddings(
        [
            make_context(document_id="apple", ticker="AAPL", embedding=[1.0, 0.0, 0.0]),
            make_context(document_id="bank", ticker="BANK", embedding=[0.0, 1.0, 0.0]),
        ]
    )


def test_query_similar_chunks_searches_everything_without_tickers(fake_client):
    store_two_companies()

    results = chroma.query_similar_chunks([0.0, 1.0, 0.0], top_k=1)
    assert fake_client.collection.last_where is None
    assert [chunk.metadata["ticker_symbol"] for chunk, _ in results] == ["BANK"]


def test_query_similar_chunks_filters_by_tickers(fake_client):
    store_two_companies()

    results = chroma.query_similar_chunks([0.0, 1.0, 0.0], top_k=1, tickers=["AAPL"])
    assert fake_client.collection.last_where == {"ticker_symbol": {"$in": ["AAPL"]}}
    assert [chunk.metadata["ticker_symbol"] for chunk, _ in results] == ["AAPL"]


def test_query_similar_chunks_returns_nothing_for_an_unknown_ticker(fake_client):
    store_two_companies()

    assert chroma.query_similar_chunks([1.0, 0.0, 0.0], top_k=5, tickers=["MSFT"]) == []


def fingerprint(ec: EmbeddingContext, model_name: str = "model-a") -> str:
    return chroma.chunk_fingerprint(ec.tokenized_context.document, ec.chunk, model_name)


def test_fingerprint_changes_with_content_metadata_and_model():
    original = fingerprint(make_context())
    assert fingerprint(make_context()) == original

    restated = make_context()
    restated.chunk.text = "Revenue was 200."
    relabelled = make_context()
    relabelled.tokenized_context.document.description = "New description"
    assert fingerprint(restated) != original
    assert fingerprint(relabelled) != original
    assert fingerprint(make_context(), model_name="model-b") != original


def test_fingerprint_ignores_filing_date():
    # A later filing that repeats a figure must not cause it to be stored again.
    repeated = make_context()
    repeated.tokenized_context.document.publish_date = datetime(2026, 6, 1, tzinfo=timezone.utc)
    assert fingerprint(repeated) == fingerprint(make_context())


def test_collection_state_returns_id_and_count(fake_client):
    chroma.store_embeddings([make_context()])
    assert chroma.collection_state() == (fake_client.collection.id, 1)


def test_existing_and_deleted_chunks_across_batches(fake_client):
    fake_client.max_batch_size = 2
    contexts = [make_context(chunk_index=i) for i in range(5)]
    ids = [chroma._chunk_id(ec) for ec in contexts]
    chroma.store_embeddings(contexts)

    chroma.delete_chunks(ids[:3])
    assert chroma.existing_chunk_ids(ids) == set(ids[3:])
