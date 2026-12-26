from datetime import date

from pydantic import BaseModel


class SourceInfo(BaseModel):
    """A data source, as described to users on the frontend's sources page."""

    # Stable identity, also used in stored IDs: don't change it once data is stored.
    id: str
    name: str
    url: str
    description: str


class CompanyCoverage(BaseModel):
    """What the vector store holds about one company from one source."""

    source_id: str
    ticker: str
    name: str
    cik: str
    # How many records (chunks) are stored.
    records: int
    # The range of dates the records were filed on, not the periods they report on.
    first_filed: date
    last_filed: date
