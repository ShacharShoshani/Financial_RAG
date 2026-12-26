from collections.abc import Sequence

from schemas import Company, CompanyCoverage, FinancialDocument


def update_coverage(
    previous: CompanyCoverage | None,
    company: Company,
    source_id: str,
    documents: Sequence[FinancialDocument],
    records: int,
    kept: int,
    pruning: bool,
) -> CompanyCoverage | None:
    """What is stored for a company after a run, or None if nothing is.

    `records` is how many chunks `documents` make up, and `kept` how many older
    ones, outside the lookback window, are still stored. Without pruning, those
    older ones have no document to read a date from, so the earlier date range is
    widened. With pruning they are gone, and the range is that of `documents`.
    """
    if not documents:
        # Without pruning, whatever an earlier run stored is still there.
        return None if pruning else previous

    filed = [document.publish_date.date() for document in documents]
    first_filed, last_filed = min(filed), max(filed)
    if previous is not None and not pruning:
        first_filed = min(first_filed, previous.first_filed)
        last_filed = max(last_filed, previous.last_filed)

    return CompanyCoverage(
        source_id=source_id,
        ticker=company.ticker,
        name=company.name,
        cik=company.cik,
        records=records + kept,
        first_filed=first_filed,
        last_filed=last_filed,
    )
