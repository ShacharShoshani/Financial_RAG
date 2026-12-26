import hashlib

import pytest

from stores import IngestionManifest, compare_fingerprints


def digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


@pytest.fixture
def manifest(tmp_path):
    manifest = IngestionManifest.for_collection("collection-a", tmp_path)
    yield manifest
    manifest.close()


def test_records_survive_reopening(manifest, tmp_path):
    manifest.record("AAPL", {digest("id"): digest("v1")})

    reopened = IngestionManifest.for_collection("collection-a", tmp_path)
    assert reopened.fingerprints("AAPL") == {digest("id"): digest("v1")}
    reopened.close()


def test_recording_again_replaces_the_fingerprint(manifest):
    manifest.record("AAPL", {digest("id"): digest("v1")})
    manifest.record("AAPL", {digest("id"): digest("v2")})

    assert manifest.fingerprints("AAPL") == {digest("id"): digest("v2")}
    assert manifest.count() == 1


def test_companies_are_kept_apart(manifest):
    manifest.record("AAPL", {digest("a"): digest("v1")})
    manifest.record("MSFT", {digest("b"): digest("v1")})

    manifest.forget("AAPL", [digest("a"), digest("b")])
    assert manifest.fingerprints("AAPL") == {}
    assert manifest.fingerprints("MSFT") == {digest("b"): digest("v1")}


def test_another_collection_starts_empty(manifest, tmp_path):
    manifest.record("AAPL", {digest("id"): digest("v1")})

    other = IngestionManifest.for_collection("collection-b", tmp_path)
    assert other.count() == 0
    other.close()


def test_compare_separates_new_changed_and_stale_chunks():
    changes = compare_fingerprints(
        known={"same": "v1", "restated": "v1", "gone": "v1"},
        current={"same": "v1", "restated": "v2", "added": "v1"},
    )

    assert changes.new == {"added": "v1"}
    assert changes.changed == {"restated": "v2"}
    assert changes.stale == ["gone"]


def test_everything_is_new_without_a_manifest():
    changes = compare_fingerprints(known={}, current={"a": "v1", "b": "v1"})

    assert changes.new == {"a": "v1", "b": "v1"}
    assert changes.changed == {}
    assert changes.stale == []
