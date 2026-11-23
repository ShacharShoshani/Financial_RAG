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
    # date, in the same filing. They share a title and filed date.
    docs = convert({
        "us-gaap": {
            "Revenues": {
                "label": "Revenues",
                "units": {"USD": [fact(start="2025-06-29"), fact(start="2024-09-29", val=400)]},
            }
        }
    })
    assert len(docs) == 2
    assert docs[0].title == docs[1].title
    assert docs[0].document_id != docs[1].document_id


def test_same_label_in_different_concepts_gets_distinct_ids():
    docs = convert({
        "us-gaap": {"Revenues": {"label": "Revenue", "units": {"USD": [fact()]}}},
        "dei": {"Revenues": {"label": "Revenue", "units": {"USD": [fact()]}}},
    })
    assert docs[0].document_id != docs[1].document_id


def test_amended_filing_gets_distinct_id():
    docs = convert({
        "us-gaap": {
            "Revenues": {
                "label": "Revenues",
                "units": {"USD": [fact(), fact(accn="0000320193-25-000099", form="10-K/A")]},
            }
        }
    })
    assert docs[0].document_id != docs[1].document_id


def test_document_id_is_stable_across_runs():
    facts = {"us-gaap": {"Revenues": {"label": "Revenues", "units": {"USD": [fact()]}}}}
    assert convert(facts)[0].document_id == convert(facts)[0].document_id
