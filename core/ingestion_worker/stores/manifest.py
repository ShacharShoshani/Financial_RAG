"""Local record of what the vector store already holds, so re-runs skip it.

The manifest maps each stored chunk's ID to a fingerprint of its content. A chunk
whose fingerprint hasn't changed needs no new embedding or upload, which are the
slow steps and, with a hosted database, the paid ones.
"""

import sqlite3
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import NamedTuple

DEFAULT_MANIFEST_DIR = Path(__file__).resolve().parents[1] / ".data" / "manifests"


class ChunkChanges(NamedTuple):
    """How a company's chunks differ from the ones already stored."""

    # Fingerprints by chunk ID: not stored yet, and stored with different content.
    new: dict[str, str]
    changed: dict[str, str]
    # IDs that are stored, but no longer in the source or the lookback window.
    stale: list[str]


def compare_fingerprints(known: Mapping[str, str], current: Mapping[str, str]) -> ChunkChanges:
    """Compare the stored chunks' fingerprints (`known`) with the source's (`current`)."""
    return ChunkChanges(
        new={i: f for i, f in current.items() if i not in known},
        changed={i: f for i, f in current.items() if i in known and known[i] != f},
        stale=[i for i in known if i not in current],
    )


class IngestionManifest:
    """The chunks stored in one collection, kept in a SQLite file.

    Record chunks only after the vector store has accepted them: a run that stops
    in between then repeats some work, but never skips a chunk that isn't stored.
    """

    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(path)
        # IDs and fingerprints are hex digests, stored as bytes to halve their size.
        # Without a rowid, rows are ordered by ticker, so a company loads in one scan.
        self._db.execute(
            "CREATE TABLE IF NOT EXISTS chunks ("
            "ticker TEXT NOT NULL, id BLOB NOT NULL, fingerprint BLOB NOT NULL, "
            "PRIMARY KEY (ticker, id)) WITHOUT ROWID"
        )
        self._db.commit()

    @classmethod
    def for_collection(
        cls, collection_id: str, directory: Path = DEFAULT_MANIFEST_DIR
    ) -> "IngestionManifest":
        """Open the manifest of one collection.

        A deleted and recreated collection gets a new ID, and so an empty manifest.
        """
        return cls(directory / f"{collection_id}.sqlite3")

    def fingerprints(self, ticker: str) -> dict[str, str]:
        """The fingerprint of every chunk recorded for a company, by chunk ID."""
        rows = self._db.execute("SELECT id, fingerprint FROM chunks WHERE ticker = ?", (ticker,))
        return {chunk_id.hex(): fingerprint.hex() for chunk_id, fingerprint in rows}

    def record(self, ticker: str, fingerprints: Mapping[str, str]) -> None:
        """Remember chunks that are now stored, replacing their earlier fingerprints."""
        with self._db:
            self._db.executemany(
                "INSERT OR REPLACE INTO chunks VALUES (?, ?, ?)",
                (
                    (ticker, bytes.fromhex(chunk_id), bytes.fromhex(fingerprint))
                    for chunk_id, fingerprint in fingerprints.items()
                ),
            )

    def forget(self, ticker: str, chunk_ids: Iterable[str]) -> None:
        """Drop chunks that are no longer stored."""
        with self._db:
            self._db.executemany(
                "DELETE FROM chunks WHERE ticker = ? AND id = ?",
                ((ticker, bytes.fromhex(chunk_id)) for chunk_id in chunk_ids),
            )

    def count(self) -> int:
        """How many chunks are recorded, across all companies."""
        return self._db.execute("SELECT COUNT(*) FROM chunks").fetchone()[0]

    def close(self) -> None:
        self._db.close()
