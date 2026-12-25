from datetime import date

import pytest

from utils import filed_since_from_env, lookback_start

TODAY = date(2026, 12, 25)


@pytest.fixture(autouse=True)
def clear_lookback_env(monkeypatch):
    monkeypatch.delenv("DATA_LOOKBACK_DAYS", raising=False)
    monkeypatch.delenv("DATA_LOOKBACK_QUARTERS", raising=False)


@pytest.mark.parametrize(
    ("today", "quarters", "expected"),
    [
        (TODAY, 0, date(2026, 10, 1)),
        (TODAY, 1, date(2026, 7, 1)),
        (TODAY, 2, date(2026, 4, 1)),
        (TODAY, 4, date(2025, 10, 1)),
        # The first and last days of a quarter belong to that quarter.
        (date(2026, 4, 1), 0, date(2026, 4, 1)),
        (date(2026, 3, 31), 0, date(2026, 1, 1)),
        # Crossing into earlier years.
        (date(2026, 1, 5), 1, date(2025, 10, 1)),
        (date(2026, 1, 5), 5, date(2024, 10, 1)),
    ],
)
def test_lookback_start_is_the_first_day_of_the_quarter(today, quarters, expected):
    assert lookback_start(today, quarters) == expected


def test_defaults_to_the_previous_quarter():
    assert filed_since_from_env(TODAY) == date(2026, 7, 1)


def test_reads_quarters_from_env(monkeypatch):
    monkeypatch.setenv("DATA_LOOKBACK_QUARTERS", "0")
    assert filed_since_from_env(TODAY) == date(2026, 10, 1)


def test_days_override_quarters(monkeypatch):
    monkeypatch.setenv("DATA_LOOKBACK_QUARTERS", "2")
    monkeypatch.setenv("DATA_LOOKBACK_DAYS", "7")
    assert filed_since_from_env(TODAY) == date(2026, 12, 18)


def test_blank_variables_count_as_unset(monkeypatch):
    monkeypatch.setenv("DATA_LOOKBACK_QUARTERS", "")
    monkeypatch.setenv("DATA_LOOKBACK_DAYS", " ")
    assert filed_since_from_env(TODAY) == date(2026, 7, 1)


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("DATA_LOOKBACK_QUARTERS", "-1"),
        ("DATA_LOOKBACK_QUARTERS", "1.5"),
        ("DATA_LOOKBACK_QUARTERS", "Q4"),
        ("DATA_LOOKBACK_DAYS", "0"),
        ("DATA_LOOKBACK_DAYS", "week"),
    ],
)
def test_invalid_values_are_rejected(monkeypatch, name, value):
    monkeypatch.setenv(name, value)
    with pytest.raises(ValueError, match=name):
        filed_since_from_env(TODAY)
