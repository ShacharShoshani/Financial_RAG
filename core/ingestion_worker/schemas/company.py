from pydantic import BaseModel


class Company(BaseModel):
    """A company to ingest, as identified by the SEC."""

    ticker: str
    # Central Index Key: the SEC's permanent numeric ID, without zero padding.
    cik: str
    name: str
