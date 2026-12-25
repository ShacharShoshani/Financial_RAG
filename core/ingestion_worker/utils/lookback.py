import os
from datetime import date, timedelta

# The current quarter so far plus one full quarter, so the window always holds a
# complete quarter of filings, even in the first days of a new one.
DEFAULT_LOOKBACK_QUARTERS = 1


def lookback_start(today: date, quarters: int) -> date:
    """First day of the calendar quarter `quarters` before the one containing `today`."""
    index = today.year * 4 + (today.month - 1) // 3 - quarters
    return date(index // 4, 3 * (index % 4) + 1, 1)


def filed_since_from_env(today: date) -> date:
    """
    Earliest filing date to ingest: `today` minus DATA_LOOKBACK_DAYS if it's set,
    otherwise the start of the quarter DATA_LOOKBACK_QUARTERS before the current one.

    Raises:
        ValueError: If the variable in use isn't a valid whole number.
    """
    # A variable left blank in .env counts as unset.
    if raw_days := os.getenv("DATA_LOOKBACK_DAYS", "").strip():
        return today - timedelta(days=_whole_number("DATA_LOOKBACK_DAYS", raw_days, minimum=1))

    raw_quarters = os.getenv("DATA_LOOKBACK_QUARTERS", "").strip()
    if not raw_quarters:
        return lookback_start(today, DEFAULT_LOOKBACK_QUARTERS)
    return lookback_start(today, _whole_number("DATA_LOOKBACK_QUARTERS", raw_quarters, minimum=0))


def _whole_number(name: str, raw: str, minimum: int) -> int:
    """Parse an environment variable's value as a whole number of at least `minimum`."""
    try:
        value = int(raw)
    except ValueError:
        value = minimum - 1
    if value < minimum:
        raise ValueError(f"{name} must be a whole number of at least {minimum}, got {raw!r}.")
    return value
