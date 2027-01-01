#!/usr/bin/env python3
"""Explicit market-calendar exceptions for the year-end holiday window.

Only the dates approved for this handling are listed here; every other
weekday is treated as a normal trading day, so a failed update on such a
day is still reported as a failure rather than being masked as a closure.
"""

from __future__ import annotations

from datetime import date
from typing import Any

# Market closed: show as 休市 and retain the last valid data. No observation
# row is fabricated for these dates.
MARKET_CLOSED_DATES: dict[str, str] = {
    "2026-12-25": "休市",
    "2026-12-28": "休市",
    "2027-01-01": "休市",
}

# Trading days with no afternoon auction: data is still fetched and
# published, but the day is explicitly marked.
NO_AFTERNOON_AUCTION_DATES: dict[str, str] = {
    "2026-12-24": "无下午拍卖",
    "2026-12-31": "无下午拍卖",
}


def market_status_for_date(day: date | str) -> dict[str, Any]:
    """Classify a date as market_closed, no_afternoon_auction, or trading_day."""
    iso = day.isoformat() if isinstance(day, date) else str(day)[:10]
    if iso in MARKET_CLOSED_DATES:
        return {
            "date": iso,
            "status": "market_closed",
            "label": MARKET_CLOSED_DATES[iso],
            "retain_last_valid_data": True,
            "note": f"{iso} 休市，保留上一有效数据。",
        }
    if iso in NO_AFTERNOON_AUCTION_DATES:
        return {
            "date": iso,
            "status": "no_afternoon_auction",
            "label": NO_AFTERNOON_AUCTION_DATES[iso],
            "retain_last_valid_data": False,
            "note": f"{iso} 无下午拍卖。",
        }
    return {
        "date": iso,
        "status": "trading_day",
        "label": "交易日",
        "retain_last_valid_data": False,
        "note": "",
    }


def is_market_closed(day: date | str) -> bool:
    iso = day.isoformat() if isinstance(day, date) else str(day)[:10]
    return iso in MARKET_CLOSED_DATES
