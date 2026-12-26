from datetime import date

import pytest

from schemas import CompanyCoverage, SourceInfo
from sources import HistoricalEdgarFetcher
from stores import catalog, chroma


class FakeCatalog:
    def __init__(self):
        self.metadatas: dict[str, dict] = {}

    def upsert(self, *, ids, embeddings, metadatas):
        assert len(ids) == len(embeddings) == len(metadatas)
        self.metadatas.update(zip(ids, metadatas))

    def get(self, *, where, include):
        ((key, value),) = where.items()
        return {"metadatas": [m for m in self.metadatas.values() if m.get(key) == value]}

    def delete(self, *, ids):
        for id_ in ids:
            del self.metadatas[id_]


class FakeClient:
    def __init__(self):
        self.collections: dict[str, FakeCatalog] = {}

    def get_or_create_collection(self, *, name, embedding_function):
        return self.collections.setdefault(name, FakeCatalog())

    def get_max_batch_size(self) -> int:
        return 1


@pytest.fixture
def client(monkeypatch) -> FakeClient:
    client = FakeClient()
    monkeypatch.setattr(chroma, "_connect", lambda: client)
    monkeypatch.setenv("CHROMA_COLLECTION", "facts")
    return client


def make_coverage(cik: str = "320193", source_id: str = "edgar", records: int = 5):
    return CompanyCoverage(
        source_id=source_id,
        ticker="AAPL",
        name="Apple Inc.",
        cik=cik,
        records=records,
        first_filed=date(2026, 7, 2),
        last_filed=date(2026, 11, 3),
    )


def test_coverage_survives_a_round_trip(client):
    catalog.save_coverage(make_coverage())
    assert catalog.load_coverage("edgar") == {"320193": make_coverage()}


def test_catalog_is_kept_apart_from_the_chunks(client):
    catalog.save_coverage(make_coverage())
    assert list(client.collections) == ["facts_catalog"]


def test_saving_again_replaces_the_row(client):
    catalog.save_coverage(make_coverage(records=5))
    catalog.save_coverage(make_coverage(records=8))
    assert catalog.load_coverage("edgar") == {"320193": make_coverage(records=8)}


def test_sources_are_kept_apart(client):
    catalog.save_source(SourceInfo(id="edgar", name="EDGAR", url="https://x.com", description="d"))
    catalog.save_coverage(make_coverage())
    catalog.save_coverage(make_coverage(source_id="news"))
    assert catalog.load_coverage("edgar") == {"320193": make_coverage()}


def test_delete_coverage_across_batches(client):
    rows = [make_coverage(cik=str(i)) for i in range(3)]
    for row in rows:
        catalog.save_coverage(row)

    catalog.delete_coverage(rows[:2])
    assert list(catalog.load_coverage("edgar")) == ["2"]


def test_stored_values_are_chroma_scalars(client):
    catalog.save_source(HistoricalEdgarFetcher.info)
    catalog.save_coverage(make_coverage())
    for metadata in client.collections["facts_catalog"].metadatas.values():
        assert all(isinstance(value, (str, int)) for value in metadata.values())
