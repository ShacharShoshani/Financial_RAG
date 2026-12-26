"""The catalog: which sources and companies the vector store covers.

The backend serves it to the frontend's sources page. It is kept beside the chunks,
in a small collection of its own, because Chroma can't list distinct companies or
find the earliest date without reading every chunk. The functions use project types
only, so moving to another database means rewriting this file, not main.py.
"""

import os

from chromadb.api.models.Collection import Collection

from schemas import CompanyCoverage, SourceInfo
from stores import chroma

# Added to the chunk collection's name. The backend's services/catalog.ts must match.
CATALOG_SUFFIX = "_catalog"
# Chroma requires a vector on every record, but the catalog is never searched by one.
PLACEHOLDER_EMBEDDING = [1.0]


def load_coverage(source_id: str) -> dict[str, CompanyCoverage]:
    """The recorded coverage of every company from one source, by CIK."""
    result = _get_catalog().get(where={"source_id": source_id}, include=["metadatas"])
    rows = [CompanyCoverage.model_validate(metadata) for metadata in result["metadatas"]]
    return {row.cik: row for row in rows}


def save_source(source: SourceInfo) -> None:
    """Add a source, or replace its description."""
    _upsert(f"source:{source.id}", {"kind": "source", **source.model_dump()})


def save_coverage(coverage: CompanyCoverage) -> None:
    """Add a company's coverage, or replace it."""
    _upsert(
        _coverage_id(coverage),
        # JSON mode turns the dates into ISO strings: Chroma has no date type.
        {"kind": "company", **coverage.model_dump(mode="json")},
    )


def delete_coverage(coverages: list[CompanyCoverage]) -> None:
    """Remove companies that no longer have anything stored."""
    client = chroma._connect()
    catalog = _get_catalog()
    for batch in chroma._batches(client, [_coverage_id(coverage) for coverage in coverages]):
        catalog.delete(ids=batch)


def _coverage_id(coverage: CompanyCoverage) -> str:
    return f"company:{coverage.source_id}:{coverage.cik}"


def _upsert(record_id: str, metadata: dict[str, str | int]) -> None:
    _get_catalog().upsert(ids=[record_id], embeddings=[PLACEHOLDER_EMBEDDING], metadatas=[metadata])


def _get_catalog() -> Collection:
    name = os.getenv("CHROMA_COLLECTION", chroma.DEFAULT_COLLECTION) + CATALOG_SUFFIX
    return chroma._connect().get_or_create_collection(name=name, embedding_function=None)
