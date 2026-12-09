"""Session finality policy for a US equity ETF feed without a finality flag."""
from functools import lru_cache

import exchange_calendars as xc
import pandas as pd

# US core equity sessions. Pin and periodically verify exceptional Nasdaq dates.
PUBLICATION_LAG = pd.Timedelta(hours=1)


@lru_cache(maxsize=8)
def schedule(first_year, last_year):
    return xc.get_calendar("XNAS", start=f"{first_year}-01-01",
                           end=f"{last_year}-12-31").schedule


def session_state(last, now):
    now = pd.Timestamp(now)
    if now.tzinfo is None:
        raise ValueError("Timezone-aware clock required")
    year = now.tz_convert("America/New_York").year
    first = min(pd.Timestamp(last).year, year - 1) if last is not None else year - 1
    calendar = schedule(first, year + 1)
    closes = pd.to_datetime(calendar["close"], utc=True)
    eligible = pd.DatetimeIndex(calendar.index[closes + PUBLICATION_LAG <= now]).tz_localize(None)
    closed = pd.DatetimeIndex(calendar.index[closes <= now]).tz_localize(None)
    latest = eligible[-1]
    day = pd.Timestamp(last).normalize() if last is not None else None
    missing = eligible[eligible > day] if day is not None else eligible[:0]
    if day is None or day not in eligible:
        status = "UNVERIFIED"
    elif len(missing):
        status = "STALE"
    elif closed[-1] > latest:
        status = "PENDING"
    else:
        status = "CURRENT"
    return latest, missing, status
