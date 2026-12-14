import json
import zipfile
from datetime import date, timedelta

from schemas import Company
from sources import historical_edgar
from sources.historical_edgar import HistoricalEdgarFetcher


def fact(**overrides) -> dict:
    base = {
        "start": "2025-06-29",
        "end": "2025-09-27",
        "val": 100,
        "accn": "0000320193-25-000079",
        "fy": 2025,
        "fp": "FY",
        "form": "10-K",
        "filed": "2025-10-31",
    }
    return {**base, **overrides}


def convert(facts: dict) -> list:
    return HistoricalEdgarFetcher._convert_edgar_json_to_text(
        {"entityName": "Apple Inc.", "facts": facts}, ticker="AAPL"
    )


def test_quarter_and_year_to_date_values_get_distinct_ids():
    # A 10-Q reports both a 3-month and a year-to-date value ending on the same
    # date, in the same filing. The period in the title and sentence tells them apart.
    docs = convert(
        {
            "us-gaap": {
                "Revenues": {
                    "label": "Revenues",
                    "units": {"USD": [fact(start="2025-06-29"), fact(start="2024-09-29", val=400)]},
                }
            }
        }
    )
    assert len(docs) == 2
    assert docs[0].title != docs[1].title
    assert docs[0].document_id != docs[1].document_id


def test_same_label_in_different_concepts_gets_distinct_ids():
    docs = convert(
        {
            "us-gaap": {"Revenues": {"label": "Revenue", "units": {"USD": [fact()]}}},
            "ifrs-full": {"Revenues": {"label": "Revenue", "units": {"USD": [fact()]}}},
        }
    )
    assert docs[0].document_id != docs[1].document_id


def test_restated_period_keeps_only_latest_filing():
    # Later 10-Ks repeat a period as a comparative, and amendments restate it.
    docs = convert(
        {
            "us-gaap": {
                "Revenues": {
                    "label": "Revenues",
                    "units": {
                        "USD": [
                            fact(val=100),
                            fact(
                                val=120,
                                accn="0000320193-26-000001",
                                form="10-K/A",
                                filed="2026-01-15",
                            ),
                            fact(val=110, accn="0000320193-25-000050", filed="2025-08-01"),
                        ]
                    },
                }
            }
        }
    )
    assert len(docs) == 1
    assert "120 USD" in docs[0].content
    assert docs[0].publish_date.date().isoformat() == "2026-01-15"


def test_restatement_keeps_the_same_id():
    facts = lambda accn: {
        "us-gaap": {"Revenues": {"label": "Revenues", "units": {"USD": [fact(accn=accn)]}}}
    }
    assert convert(facts("a"))[0].document_id == convert(facts("b"))[0].document_id


def test_document_id_is_stable_across_runs():
    facts = {"us-gaap": {"Revenues": {"label": "Revenues", "units": {"USD": [fact()]}}}}
    assert convert(facts)[0].document_id == convert(facts)[0].document_id


def test_sentence_states_company_ticker_and_period():
    docs = convert(
        {
            "us-gaap": {
                "Revenues": {
                    "label": "Revenues",
                    "units": {
                        "USD": [fact(start="2023-10-01", end="2024-09-28", val=391035000000)]
                    },
                }
            }
        }
    )
    assert docs[0].content == (
        "Apple Inc. (AAPL) reported Revenues of 391,035,000,000 USD "
        "for the fiscal year from 2023-10-01 to 2024-09-28."
    )


def test_describe_period():
    describe = HistoricalEdgarFetcher._describe_period
    assert describe(None, "2024-09-28") == "as of 2024-09-28"
    assert describe("", "2024-09-28") == "as of 2024-09-28"
    # 53-week fiscal year and 14-week quarter still round to 12 and 3 months.
    assert (
        describe("2022-09-25", "2023-09-30") == "for the fiscal year from 2022-09-25 to 2023-09-30"
    )
    assert describe("2022-09-25", "2022-12-31") == "for the quarter from 2022-09-25 to 2022-12-31"
    assert (
        describe("2023-10-01", "2024-03-30")
        == "for the 6-month period from 2023-10-01 to 2024-03-30"
    )
    assert (
        describe("2023-10-01", "2024-06-29")
        == "for the 9-month period from 2023-10-01 to 2024-06-29"
    )
    assert describe("bad", "2024-06-29") == "for the period from bad to 2024-06-29"


def test_non_financial_taxonomies_are_skipped():
    docs = convert(
        {
            "dei": {"EntityPublicFloat": {"label": "Public Float", "units": {"USD": [fact()]}}},
            "ffd": {"FeeAmount": {"label": "Fee", "units": {"USD": [fact()]}}},
            "us-gaap": {"Revenues": {"label": "Revenues", "units": {"USD": [fact()]}}},
        }
    )
    assert [d.document_id.split(":")[2] for d in docs] == ["us-gaap"]


def test_empty_label_falls_back_to_concept_name():
    docs = convert({"us-gaap": {"Revenues": {"label": "", "units": {"USD": [fact()]}}}})
    assert "reported Revenues of" in docs[0].content


def test_incomplete_facts_are_skipped():
    docs = convert(
        {
            "us-gaap": {
                "Revenues": {"label": "Revenues", "units": {"USD": [fact(val=None), fact(end="")]}}
            }
        }
    )
    assert docs == []


def test_filed_since_keeps_only_recently_filed_facts():
    docs = HistoricalEdgarFetcher._convert_edgar_json_to_text(
        {
            "entityName": "Apple Inc.",
            "facts": {
                "us-gaap": {
                    "Revenues": {
                        "label": "Revenues",
                        "units": {
                            "USD": [
                                fact(start="2023-07-02", end="2023-09-30", filed="2023-11-03"),
                                fact(filed="2025-10-31"),
                            ]
                        },
                    }
                }
            },
        },
        ticker="AAPL",
        filed_since=date(2025, 10, 31),
    )
    assert [doc.publish_date.date() for doc in docs] == [date(2025, 10, 31)]


def test_filed_since_judges_a_period_by_its_latest_filing():
    # A recent 10-K repeats an older period as a comparative, so its latest
    # filing is recent and the period is kept, with the restated value.
    docs = HistoricalEdgarFetcher._convert_edgar_json_to_text(
        {
            "entityName": "Apple Inc.",
            "facts": {
                "us-gaap": {
                    "Revenues": {
                        "label": "Revenues",
                        "units": {
                            "USD": [
                                fact(val=100, filed="2024-11-01"),
                                fact(val=110, filed="2025-10-31"),
                            ]
                        },
                    }
                }
            },
        },
        ticker="AAPL",
        filed_since=date(2025, 1, 1),
    )
    assert len(docs) == 1
    assert "110" in docs[0].content


def test_filed_since_drops_facts_without_a_valid_filing_date():
    assert not HistoricalEdgarFetcher._filed_on_or_after({}, date(2025, 1, 1))
    assert not HistoricalEdgarFetcher._filed_on_or_after({"filed": "n/a"}, date(2025, 1, 1))
    assert HistoricalEdgarFetcher._filed_on_or_after({}, None)


def test_list_companies_dedupes_ciks_and_needs_a_facts_file(tmp_path, monkeypatch):
    fetcher = HistoricalEdgarFetcher(user_agent="test (test@example.com)", data_dir=str(tmp_path))
    fetcher.extracted_dir.mkdir()
    (fetcher.extracted_dir / "CIK0001652044.json").write_text("{}")
    (fetcher.extracted_dir / "CIK0000320193.json").write_text("{}")

    tickers = {
        "0": {"cik_str": 1652044, "ticker": "GOOGL", "title": "Alphabet Inc."},
        "1": {"cik_str": 320193, "ticker": "AAPL", "title": "Apple Inc."},
        "2": {"cik_str": 1652044, "ticker": "GOOG", "title": "Alphabet Inc."},
        "3": {"cik_str": 999, "ticker": "NOFILE", "title": "No Facts Corp."},
    }
    calls = []

    class FakeResponse:
        content = json.dumps(tickers).encode()
        url = historical_edgar.COMPANY_TICKERS_URL
        elapsed = timedelta(seconds=0.1)

        def raise_for_status(self):
            pass

    def fake_get(url, **kwargs):
        calls.append(url)
        return FakeResponse()

    monkeypatch.setattr(historical_edgar.requests, "get", fake_get)

    assert fetcher.list_companies() == [
        Company(ticker="GOOGL", cik="1652044", name="Alphabet Inc."),
        Company(ticker="AAPL", cik="320193", name="Apple Inc."),
    ]
    # The ticker map is cached, so a second call doesn't download it again.
    fetcher.list_companies()
    assert calls == [historical_edgar.COMPANY_TICKERS_URL]
    assert [(t.url, t.num_bytes) for t in fetcher.transfers] == [
        (historical_edgar.COMPANY_TICKERS_URL, len(json.dumps(tickers)))
    ]


def make_archive(path, files: dict[str, str]) -> bytes:
    with zipfile.ZipFile(path, "w") as zf:
        for name, text in files.items():
            zf.writestr(name, text)
    return path.read_bytes()


class FakeStreamResponse:
    def __init__(self, content: bytes):
        self.content = content
        self.headers = {"content-length": str(len(content))}
        self.url = historical_edgar.COMPANYFACTS_ZIP_URL
        self.elapsed = timedelta(seconds=0.25)

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def raise_for_status(self):
        pass

    def iter_content(self, chunk_size):
        for start in range(0, len(self.content), chunk_size):
            yield self.content[start : start + chunk_size]


def test_prepare_dataset_downloads_extracts_and_reports_sizes(tmp_path, monkeypatch):
    archive = make_archive(
        tmp_path / "source.zip", {"CIK0000320193.json": "{}", "CIK0000789019.json": '{"a": 1}'}
    )
    calls = []

    def fake_get(url, **kwargs):
        calls.append(url)
        return FakeStreamResponse(archive)

    monkeypatch.setattr(historical_edgar.requests, "get", fake_get)
    fetcher = HistoricalEdgarFetcher(user_agent="test", data_dir=str(tmp_path / "data"))

    stats = fetcher.prepare_dataset()

    assert stats.downloaded and stats.extracted
    assert stats.archive_bytes == len(archive)
    assert stats.extracted_files == 2
    assert stats.extracted_bytes == len("{}") + len('{"a": 1}')
    assert (fetcher.extracted_dir / "CIK0000320193.json").exists()
    # No partial download or extraction is left behind.
    assert sorted(p.name for p in fetcher.data_dir.iterdir()) == [
        "companyfacts",
        "companyfacts.zip",
    ]
    # Later calls in the same run reuse the result instead of checking again.
    assert fetcher.prepare_dataset() is stats
    assert calls == [historical_edgar.COMPANYFACTS_ZIP_URL]
    [transfer] = fetcher.transfers
    assert transfer.url == historical_edgar.COMPANYFACTS_ZIP_URL
    assert transfer.num_bytes == len(archive)
    assert transfer.latency_seconds == 0.25


def test_prepare_dataset_reuses_extracted_files(tmp_path, monkeypatch):
    monkeypatch.setattr(historical_edgar.requests, "get", None)  # must not download
    fetcher = HistoricalEdgarFetcher(user_agent="test", data_dir=str(tmp_path))
    fetcher.extracted_dir.mkdir()
    (fetcher.extracted_dir / "CIK0000320193.json").write_text("{}")

    stats = fetcher.prepare_dataset()

    assert not stats.downloaded and not stats.extracted
    assert stats.archive_bytes is None
    assert fetcher.transfers == []
    assert (stats.extracted_files, stats.extracted_bytes) == (1, 2)


def test_prepare_dataset_redoes_an_interrupted_extraction(tmp_path, monkeypatch):
    monkeypatch.setattr(historical_edgar.requests, "get", None)  # archive is already on disk
    fetcher = HistoricalEdgarFetcher(user_agent="test", data_dir=str(tmp_path))
    make_archive(fetcher.zip_path, {"CIK0000320193.json": "{}"})
    leftover = tmp_path / "companyfacts.partial"
    leftover.mkdir()
    (leftover / "half-written.json").write_text("{")

    stats = fetcher.prepare_dataset()

    assert not stats.downloaded and stats.extracted
    assert [p.name for p in fetcher.extracted_dir.iterdir()] == ["CIK0000320193.json"]
    assert not leftover.exists()
