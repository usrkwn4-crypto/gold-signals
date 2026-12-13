"""News filter: no new trades around high-impact USD events.

Live:     uses the Forex Factory weekly calendar feed (this week + next week), cached in
          data/news_cache.json and refreshed every NEWS_REFRESH_HOURS.
Backtest: the feed has no history, so a rule-based proxy is used instead:
          FOMC decisions (official dates below) and NFP (first Friday of the month, 08:30 New York).
          CPI, PCE, GDP etc. are NOT in the proxy, so backtest results understate the filter.
"""
import json
import os
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pandas as pd
import requests

import config as cfg

CACHE = os.path.join("data", "news_cache.json")
FEEDS = ["https://nfs.faireconomy.media/ff_calendar_thisweek.json",
         "https://nfs.faireconomy.media/ff_calendar_nextweek.json"]
NY = ZoneInfo("America/New_York")

# FOMC statement days (14:00 New York). Source: federalreserve.gov meeting calendars.
FOMC_DATES = [
    "2024-01-31", "2024-03-20", "2024-05-01", "2024-06-12", "2024-07-31", "2024-09-18", "2024-11-07", "2024-12-18",
    "2025-01-29", "2025-03-19", "2025-05-07", "2025-06-18", "2025-07-30", "2025-09-17", "2025-10-29", "2025-12-10",
    "2026-01-28", "2026-03-18", "2026-04-29", "2026-06-17", "2026-07-29", "2026-09-16", "2026-10-28", "2026-12-09",
]


# ---------------------------------------------------------------- live calendar
def _download() -> list[dict]:
    events = []
    for url in FEEDS:
        try:
            r = requests.get(url, headers={"User-Agent": "Mozilla/5.0 gold-bot"}, timeout=20)
            if r.ok:
                events += r.json()
        except (requests.RequestException, ValueError):
            pass
    return events


def load_events(force: bool = False) -> list[dict]:
    """High-impact events for NEWS_CURRENCIES as [{'title', 'country', 'when' (UTC datetime)}]."""
    cached = None
    if os.path.exists(CACHE):
        with open(CACHE, encoding="utf-8") as f:
            cached = json.load(f)
    fresh = cached and (datetime.now(timezone.utc).timestamp() - cached["fetched"]) < cfg.NEWS_REFRESH_HOURS * 3600
    if force or not fresh:
        events = _download()
        if events:
            cached = {"fetched": datetime.now(timezone.utc).timestamp(), "events": events}
            os.makedirs("data", exist_ok=True)
            with open(CACHE, "w", encoding="utf-8") as f:
                json.dump(cached, f)
    if not cached:
        return []
    out, seen = [], set()
    for e in cached["events"]:
        if e.get("country") not in cfg.NEWS_CURRENCIES or e.get("impact") not in cfg.NEWS_IMPACT:
            continue
        when = datetime.fromisoformat(e["date"]).astimezone(timezone.utc)
        key = (e["title"], when)
        if key not in seen:
            seen.add(key)
            out.append({"title": e["title"], "country": e["country"], "when": when})
    return sorted(out, key=lambda e: e["when"])


def blocked(now: datetime | None = None, events: list[dict] | None = None) -> dict | None:
    """Return the event that blocks trading at `now` (UTC), or None if trading is allowed."""
    if not cfg.NEWS_FILTER:
        return None
    now = now or datetime.now(timezone.utc)
    for e in events if events is not None else load_events():
        if e["when"] - timedelta(minutes=cfg.NEWS_BEFORE_MIN) <= now <= e["when"] + timedelta(minutes=cfg.NEWS_AFTER_MIN):
            return e
    return None


def next_event(now: datetime | None = None, events: list[dict] | None = None) -> dict | None:
    now = now or datetime.now(timezone.utc)
    upcoming = [e for e in (events if events is not None else load_events())
                if e["when"] + timedelta(minutes=cfg.NEWS_AFTER_MIN) >= now]
    return upcoming[0] if upcoming else None


# ---------------------------------------------------------------- backtest proxy
def _ny_to_utc(d: date, hour: int, minute: int) -> pd.Timestamp:
    return pd.Timestamp(datetime(d.year, d.month, d.day, hour, minute, tzinfo=NY).astimezone(timezone.utc)).tz_localize(None)


def historical_events(start: pd.Timestamp, end: pd.Timestamp) -> list[tuple[pd.Timestamp, str]]:
    events = [(_ny_to_utc(date.fromisoformat(d), 14, 0), "FOMC") for d in FOMC_DATES]
    month = pd.Timestamp(start.year, start.month, 1)
    while month <= end:
        nfp = month + pd.Timedelta(days=(4 - month.weekday()) % 7)  # first Friday
        if nfp.month == 1 and nfp.day == 1:
            nfp += pd.Timedelta(days=7)            # New Year's Day -> second Friday
        elif nfp.month == 7 and nfp.day in (3, 4):
            nfp -= pd.Timedelta(days=1)            # Independence Day (observed) -> Thursday
        events.append((_ny_to_utc(nfp.date(), 8, 30), "NFP"))
        month += pd.offsets.MonthBegin(1)
    return [(t, n) for t, n in events if start <= t <= end]


def historical_block_mask(index: pd.DatetimeIndex, bar_minutes: int = 60) -> pd.Series:
    """True for bars whose ENTRY time (bar close) falls inside a news window."""
    entry = index + pd.Timedelta(minutes=bar_minutes)
    mask = pd.Series(False, index=index)
    for t, _ in historical_events(index[0] - pd.Timedelta(days=1), index[-1] + pd.Timedelta(days=1)):
        lo = t - pd.Timedelta(minutes=cfg.NEWS_BEFORE_MIN)
        hi = t + pd.Timedelta(minutes=cfg.NEWS_AFTER_MIN)
        mask |= (entry >= lo) & (entry <= hi)
    return mask


if __name__ == "__main__":
    evs = load_events(force=True)
    print(f"{len(evs)} high-impact {'/'.join(cfg.NEWS_CURRENCIES)} events in feed")
    for e in evs:
        print(f"  {e['when']:%a %d %b %H:%M} UTC  {e['title']}")
    b = blocked(events=evs)
    print("Trading now:", f"BLOCKED by {b['title']}" if b else "allowed")
