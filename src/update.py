#!/usr/bin/env python3
"""Fetch normalized gold data, calculate monitoring metrics, and write dashboard files.

The source is intentionally configurable because exchange download endpoints can change.
Set GOLD_DATA_URL to a CSV or JSON endpoint with the columns documented in README.md.
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import math
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import Request, urlopen


ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data"
HISTORY_PATH = DATA_DIR / "gold_iv_history.csv"
LATEST_PATH = DATA_DIR / "latest.json"
FIELDS = [
    "date",
    "spot",
    "shfe_iv",
    "sge_iv",
    "hv20",
    "iv_percentile",
    "iv_rank",
    "shfe_iv_change_5d",
    "sge_iv_change_5d",
    "signal",
]


def fetch_text(url: str) -> str:
    request = Request(url, headers={"User-Agent": "gold-traceable-dashboard/1.0"})
    with urlopen(request, timeout=30) as response:
        return response.read().decode("utf-8-sig")


def parse_rows(payload: str, source_name: str) -> list[dict[str, str]]:
    try:
        decoded = json.loads(payload)
    except json.JSONDecodeError:
        decoded = None

    if decoded is not None:
        if isinstance(decoded, dict):
            decoded = decoded.get("rows") or decoded.get("data") or decoded.get("items")
        if not isinstance(decoded, list):
            raise ValueError(f"{source_name} JSON must contain a list or rows/data/items list")
        return [dict(row) for row in decoded if isinstance(row, dict)]

    reader = csv.DictReader(io.StringIO(payload))
    if not reader.fieldnames:
        raise ValueError(f"{source_name} does not contain a CSV header")
    return [dict(row) for row in reader]


def value(row: dict[str, object], *names: str) -> object:
    lowered = {str(key).strip().lower(): item for key, item in row.items()}
    for name in names:
        if name in lowered and lowered[name] not in (None, ""):
            return lowered[name]
    return None


def number(raw: object, field: str, row_date: str) -> float | None:
    if raw in (None, ""):
        return None
    try:
        return round(float(str(raw).replace(",", "").strip().rstrip("%")), 6)
    except ValueError as exc:
        raise ValueError(f"Invalid {field} value {raw!r} on {row_date}") from exc


def normalize(rows: list[dict[str, object]]) -> list[dict[str, object]]:
    normalized: dict[str, dict[str, object]] = {}
    for raw in rows:
        raw_date = value(raw, "date", "trade_date", "trading_date")
        if raw_date is None:
            continue
        row_date = str(raw_date)[:10]
        row = {
            "date": row_date,
            "spot": number(value(raw, "spot", "spot_price", "close", "settle"), "spot", row_date),
            "shfe_iv": number(value(raw, "shfe_iv", "shfe_30d_iv", "iv_shfe"), "shfe_iv", row_date),
            "sge_iv": number(value(raw, "sge_iv", "sge_1m_iv", "iv_sge"), "sge_iv", row_date),
            "hv20": number(value(raw, "hv20", "historical_volatility_20"), "hv20", row_date),
        }
        if not row["spot"] or not row["shfe_iv"] or not row["sge_iv"]:
            continue
        normalized[row_date] = row
    if not normalized:
        raise ValueError("No valid rows found. Required fields are date, spot, shfe_iv and sge_iv")
    return [normalized[key] for key in sorted(normalized)]


def trailing_percentile(value_now: float, values: list[float]) -> float:
    if not values:
        return 50.0
    return round(sum(item <= value_now for item in values) / len(values) * 100, 2)


def calculate(rows: list[dict[str, object]]) -> list[dict[str, object]]:
    spot_values: list[float] = []
    iv_values: list[float] = []
    for index, row in enumerate(rows):
        spot = float(row["spot"])
        iv = float(row["shfe_iv"])
        spot_values.append(spot)
        iv_values.append(iv)
        returns = [math.log(spot_values[item] / spot_values[item - 1]) for item in range(max(1, index - 19), index + 1) if spot_values[item - 1] > 0]
        row["hv20"] = round(math.sqrt(252) * math.sqrt(sum(item * item for item in returns) / len(returns)) * 100, 2) if len(returns) >= 2 else row.get("hv20")
        window = iv_values[max(0, index - 251) : index + 1]
        minimum, maximum = min(window), max(window)
        row["iv_percentile"] = trailing_percentile(iv, window)
        row["iv_rank"] = round((iv - minimum) / (maximum - minimum) * 100, 2) if maximum > minimum else 50.0
        if index >= 5:
            row["shfe_iv_change_5d"] = round(iv - float(rows[index - 5]["shfe_iv"]), 2)
            row["sge_iv_change_5d"] = round(float(row["sge_iv"]) - float(rows[index - 5]["sge_iv"]), 2)
        else:
            row["shfe_iv_change_5d"] = None
            row["sge_iv_change_5d"] = None
        shfe_change = row["shfe_iv_change_5d"] or 0
        sge_change = row["sge_iv_change_5d"] or 0
        percentile = float(row["iv_percentile"])
        if sge_change >= 3 or shfe_change >= 3:
            row["signal"] = "Risk alert"
        elif percentile <= 20:
            row["signal"] = "Watch buy"
        elif percentile >= 80 and sge_change <= -2:
            row["signal"] = "Reduce"
        else:
            row["signal"] = "Neutral"
    return rows


def read_existing() -> list[dict[str, object]]:
    if not HISTORY_PATH.exists():
        return []
    with HISTORY_PATH.open(newline="", encoding="utf-8") as handle:
        return normalize(list(csv.DictReader(handle)))


def write_outputs(rows: list[dict[str, object]], source: str) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    with HISTORY_PATH.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows({field: row.get(field) for field in FIELDS} for row in rows)
    latest = rows[-1]
    payload = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "source": source,
        "latest": latest,
        "rows": rows,
    }
    LATEST_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-url", default=os.getenv("GOLD_DATA_URL"), help="CSV or JSON endpoint")
    parser.add_argument("--input", type=Path, help="Local CSV or JSON source, useful for a dry run")
    args = parser.parse_args()
    if not args.source_url and not args.input:
        print("GOLD_DATA_URL is required. Set it to a normalized CSV/JSON endpoint or pass --input.", file=sys.stderr)
        return 2
    source = str(args.input) if args.input else args.source_url
    try:
        payload = args.input.read_text(encoding="utf-8-sig") if args.input else fetch_text(args.source_url)
        incoming = normalize(parse_rows(payload, source))
        merged = {row["date"]: row for row in read_existing()}
        merged.update({row["date"]: row for row in incoming})
        rows = calculate([merged[key] for key in sorted(merged)])
        write_outputs(rows, source)
        print(f"Wrote {len(rows)} rows. Latest {rows[-1]['date']} signal: {rows[-1]['signal']}")
        return 0
    except Exception as exc:  # noqa: BLE001
        print(f"Daily update failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
