from pydantic import BaseModel


class StoredChunk(BaseModel):
    """A chunk as read back from the vector store."""

    id: str
    text: str
    metadata: dict[str, str | int | float | bool]
    embedding: list[float]
