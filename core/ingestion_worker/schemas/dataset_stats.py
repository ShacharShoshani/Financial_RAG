from pydantic import BaseModel


class DatasetStats(BaseModel):
    """What it took to get a bulk dataset onto local disk, for sizing hardware."""

    # Whether this run downloaded the archive, or reused one already on disk.
    downloaded: bool
    # Whether this run extracted the archive, or reused files already extracted.
    extracted: bool
    # Size of the archive on disk. None if it was deleted after an earlier extraction.
    archive_bytes: int | None
    download_seconds: float = 0.0
    extract_seconds: float = 0.0
    extracted_bytes: int
    extracted_files: int
