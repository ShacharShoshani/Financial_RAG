from datetime import date, datetime, timezone

from schemas import Company, CompanyCoverage, FinancialDocument
from utils import update_coverage

APPLE = Company(ticker="AAPL", cik="320193", name="Apple Inc.")
PREVIOUS = CompanyCoverage(
    source_id="edgar",
    ticker="AAPL",
    name="Apple Inc.",
    cik="320193",
    records=10,
    first_filed=date(2026, 1, 30),
    last_filed=date(2026, 5, 1),
)


def filed_on(*days: date) -> list[FinancialDocument]:
    return [
        FinancialDocument(
            document_id=str(day),
            title="Revenue",
            content="Revenue was 100.",
            ticker_symbol="AAPL",
            document_type="historical_company_facts",
            publish_date=datetime(day.year, day.month, day.day, tzinfo=timezone.utc),
            publisher="SEC EDGAR",
            source_url="https://example.com/companyfacts.zip",
        )
        for day in days
    ]


def update(previous, documents, records=0, kept=0, pruning=False):
    return update_coverage(previous, APPLE, "edgar", documents, records, kept, pruning)


def test_first_run_uses_the_documents_dates():
    documents = filed_on(date(2026, 8, 1), date(2026, 7, 2), date(2026, 11, 3))

    coverage = update(None, documents, records=3)
    assert (coverage.first_filed, coverage.last_filed) == (date(2026, 7, 2), date(2026, 11, 3))
    assert coverage.records == 3
    assert (coverage.ticker, coverage.cik, coverage.name) == ("AAPL", "320193", "Apple Inc.")


def test_kept_records_widen_the_range():
    coverage = update(PREVIOUS, filed_on(date(2026, 11, 3)), records=4, kept=10)

    assert (coverage.first_filed, coverage.last_filed) == (date(2026, 1, 30), date(2026, 11, 3))
    assert coverage.records == 14


def test_a_shorter_window_does_not_move_the_last_date_back():
    coverage = update(PREVIOUS, filed_on(date(2026, 3, 1)), records=1, kept=9)
    assert coverage.last_filed == date(2026, 5, 1)


def test_pruning_replaces_the_range():
    coverage = update(PREVIOUS, filed_on(date(2026, 11, 3)), records=4, pruning=True)

    assert (coverage.first_filed, coverage.last_filed) == (date(2026, 11, 3), date(2026, 11, 3))
    assert coverage.records == 4


def test_no_documents_in_the_window():
    assert update(PREVIOUS, []) == PREVIOUS
    assert update(PREVIOUS, [], pruning=True) is None
    assert update(None, []) is None
