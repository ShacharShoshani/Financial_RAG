from datetime import datetime, timezone

import pytest

from schemas import EmbeddingContext, FinancialDocument, TextChunk, TokenizedContext
from stores import chroma


class FakeCollection:
    def __init__(self):
        self.points: dict[str, dict] = {}
        self.upsert_calls = 0

    def upsert(self, *, ids, embeddings, documents, metadatas):
        self.upsert_calls += 1
        for id_, embedding, document, metadata in zip(ids, embeddings, documents, metadatas):
            self.points[id_] = {"embedding": embedding, "document": document, "metadata": metadata}

    def count(self) -> int:
        return len(self.points)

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
) -> EmbeddingContext:
    document = FinancialDocument(
        document_id=document_id,
        title="AAPL Revenues as of 2025-09-27",
        content="Revenue was 100.",
        ticker_symbol="AAPL",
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
        embedding=[0.1, 0.2, 0.3],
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

    record = chroma.fetch_stored_chunk(context)
    assert record is not None
    assert record.id == chroma._chunk_id(context)
    assert record.text == "Revenue was 100."
    assert record.metadata["ticker_symbol"] == "AAPL"
    assert record.embedding == [0.1, 0.2, 0.3]


def test_fetch_stored_chunk_returns_none_when_missing(fake_client):
    assert chroma.fetch_stored_chunk(make_context()) is None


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
