from pydantic import BaseModel


class NetworkTransfer(BaseModel):
    """One download the pipeline made, measured to describe the connection it used."""

    url: str
    num_bytes: int
    # From sending the request until the response body was fully read.
    seconds: float
    # From sending the request until the response headers arrived: DNS, TCP and
    # TLS setup plus the server's response time.
    latency_seconds: float
