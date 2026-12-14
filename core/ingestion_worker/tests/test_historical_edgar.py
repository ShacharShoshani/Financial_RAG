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
