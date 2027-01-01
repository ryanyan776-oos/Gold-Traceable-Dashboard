#!/usr/bin/env python3
"""Merge official gold volatility observations, calculate metrics/signals/quality, and publish dashboard JSON/CSV."""

from __future__ import annotations

import argparse
import csv
import io
import json
import math
import os
import sys
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any
from urllib.request import Request, urlopen

try:
    from market_calendar import is_market_closed, market_status_for_date
except ImportError:  # imported as src.update from the repo root
    from src.market_calendar import is_market_closed, market_status_for_date

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data"
HISTORY_PATH = DATA_DIR / "gold_iv_history.csv"
LATEST_PATH = DATA_DIR / "latest.json"
RUN_HISTORY_PATH = DATA_DIR / "run_history.json"

FIELDS = [
    "date",
    "spot",
    "spot_contract",
    "shfe_iv",
    "sge_iv",
    "sge_1w",
    "sge_3m",
    "sge_6m",
    "sge_1y",
    "sge_1m_rr25",
    "sge_1m_bf25",
    "ma20",
    "ma60",
    "hv20",
    "iv_percentile",
    "iv_rank",
    "cross_spread",
    "term_slope",
    "term_regime",
    "spot_change_1d_pct",
    "shfe_iv_change_1d",
    "shfe_iv_change_5d",
    "shfe_iv_change_20d",
    "sge_iv_change_1d",
    "sge_iv_change_5d",
    "sge_iv_change_20d",
    "signal",
    "signal_strength",
    "signal_reason",
    "fwd_ret_20d",
    "fwd_ret_60d",
    "data_source",
    "quality_status",
    "anomaly_flags",
    "missing_fields",
    "market_note",
]

RAW_FIELDS = (
    "spot",
    "spot_contract",
    "shfe_iv",
    "sge_iv",
    "sge_1w",
    "sge_3m",
    "sge_6m",
    "sge_1y",
    "sge_1m_rr25",
    "sge_1m_bf25",
    "data_source",
    "market_note",
)


def fetch_text(url: str) -> str:
    request = Request(url, headers={"User-Agent": "gold-traceable-dashboard/2.0"})
    with urlopen(request, timeout=30) as response:
        return response.read().decode("utf-8-sig")


def parse_payload(payload: str, source_name: str) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    meta: dict[str, Any] = {}
    try:
        decoded = json.loads(payload)
    except json.JSONDecodeError:
        decoded = None

    if decoded is not None:
        if isinstance(decoded, dict):
            meta = {k: v for k, v in decoded.items() if k not in ("rows", "data", "items")}
            rows = decoded.get("rows") or decoded.get("data") or decoded.get("items") or []
        elif isinstance(decoded, list):
            rows = decoded
        else:
            raise ValueError(f"{source_name} JSON must contain a list or rows/data/items list")
        return [dict(r) for r in rows if isinstance(r, dict)], meta

    reader = csv.DictReader(io.StringIO(payload))
    if not reader.fieldnames:
        raise ValueError(f"{source_name} does not contain a CSV header")
    return [dict(r) for r in reader], meta


def pick_val(row: dict[str, Any], *names: str) -> Any:
    lowered = {str(k).strip().lower(): v for k, v in row.items()}
    for name in names:
        if name in lowered and lowered[name] not in (None, "", "None", "null"):
            return lowered[name]
    return None


def parse_num(raw: Any, field: str, row_date: str) -> float | None:
    if raw in (None, "", "None", "null"):
        return None
    try:
        val = float(str(raw).replace(",", "").strip().rstrip("%"))
        return round(val, 4) if math.isfinite(val) else None
    except ValueError as exc:
        raise ValueError(f"Invalid {field} value {raw!r} on {row_date}") from exc


def normalize(rows: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], int]:
    """Normalize input rows while counting duplicate dates."""
    normalized: dict[str, dict[str, Any]] = {}
    duplicate_count = 0
    for raw in rows:
        raw_date = pick_val(raw, "date", "trade_date", "trading_date")
        if raw_date is None:
            continue
        row_date = str(raw_date).strip()[:10]
        if len(row_date) != 10 or row_date[4] != "-":
            continue
        if row_date in normalized:
            duplicate_count += 1
        spot = parse_num(pick_val(raw, "spot", "spot_price", "close", "settle"), "spot", row_date)
        shfe_iv = parse_num(pick_val(raw, "shfe_iv", "shfe_30d_iv", "iv_shfe"), "shfe_iv", row_date)
        sge_iv = parse_num(pick_val(raw, "sge_iv", "sge_1m_iv", "iv_sge"), "sge_iv", row_date)
        if spot is None or spot <= 0:
            continue
        row: dict[str, Any] = {
            "date": row_date,
            "spot": spot,
            "spot_contract": str(pick_val(raw, "spot_contract", "contract") or ""),
            "shfe_iv": shfe_iv,
            "sge_iv": sge_iv,
            "sge_1w": parse_num(pick_val(raw, "sge_1w"), "sge_1w", row_date),
            "sge_3m": parse_num(pick_val(raw, "sge_3m"), "sge_3m", row_date),
            "sge_6m": parse_num(pick_val(raw, "sge_6m"), "sge_6m", row_date),
            "sge_1y": parse_num(pick_val(raw, "sge_1y"), "sge_1y", row_date),
            "sge_1m_rr25": parse_num(pick_val(raw, "sge_1m_rr25", "rr25"), "sge_1m_rr25", row_date),
            "sge_1m_bf25": parse_num(pick_val(raw, "sge_1m_bf25", "bf25"), "sge_1m_bf25", row_date),
            "data_source": str(
                pick_val(raw, "data_source", "source")
                or ("SHFE+SGE Official" if sge_iv is not None and shfe_iv is not None else "SHFE Official (SGE Missing)")
            ),
            # Explicit calendar marking, e.g. 无下午拍卖 on 2026-12-24 / 2026-12-31.
            "market_note": str(pick_val(raw, "market_note") or market_status_for_date(row_date)["note"]),
        }
        normalized[row_date] = row
    return [normalized[k] for k in sorted(normalized)], duplicate_count


def merge_row(existing: dict[str, Any], incoming: dict[str, Any]) -> dict[str, Any]:
    """Merge incoming row onto existing row, keeping non-null values from incoming without wiping good prior fields."""
    merged = dict(existing)
    for field in RAW_FIELDS:
        inc_val = incoming.get(field)
        if inc_val not in (None, ""):
            merged[field] = inc_val
    # Refresh source label cleanly
    if merged.get("shfe_iv") is not None and merged.get("sge_iv") is not None:
        if "Missing" in str(merged.get("data_source", "")) or not merged.get("data_source"):
            merged["data_source"] = "SHFE+SGE Official"
    elif merged.get("shfe_iv") is not None and merged.get("sge_iv") is None:
        merged["data_source"] = "SHFE Official (SGE Missing)"
    return merged


def trailing_percentile(val: float, values: list[float]) -> float:
    if not values:
        return 50.0
    return round(sum(x <= val for x in values) / len(values) * 100.0, 2)


def sample_hv(log_returns: list[float]) -> float | None:
    n = len(log_returns)
    if n < 5:
        return None
    mean_r = sum(log_returns) / n
    var = sum((r - mean_r) ** 2 for r in log_returns) / (n - 1)
    return round(math.sqrt(252.0 * var) * 100.0, 2)


def calculate(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    spot_series: list[float] = []
    shfe_iv_history: list[float] = []
    parsed_dates = [date.fromisoformat(r["date"]) for r in rows]

    for i, row in enumerate(rows):
        spot = float(row["spot"])
        spot_series.append(spot)
        shfe_iv = row.get("shfe_iv")
        sge_iv = row.get("sge_iv")

        # Moving averages
        row["ma20"] = round(sum(spot_series[i - 19 : i + 1]) / 20.0, 2) if i >= 19 else None
        row["ma60"] = round(sum(spot_series[i - 59 : i + 1]) / 60.0, 2) if i >= 59 else None

        # 1D spot return & HV20
        if i >= 1 and spot_series[i - 1] > 0:
            row["spot_change_1d_pct"] = round((spot / spot_series[i - 1] - 1.0) * 100.0, 2)
        else:
            row["spot_change_1d_pct"] = None

        returns: list[float] = []
        for j in range(max(1, i - 19), i + 1):
            if spot_series[j - 1] > 0 and spot_series[j] > 0:
                returns.append(math.log(spot_series[j] / spot_series[j - 1]))
        row["hv20"] = sample_hv(returns)

        # SHFE IV percentile & rank over trailing 252 trading days
        if shfe_iv is not None:
            shfe_iv_history.append(float(shfe_iv))
            window = shfe_iv_history[-252:]
            lo, hi = min(window), max(window)
            row["iv_percentile"] = trailing_percentile(float(shfe_iv), window)
            row["iv_rank"] = round((float(shfe_iv) - lo) / (hi - lo) * 100.0, 2) if hi > lo else 50.0
        else:
            row["iv_percentile"] = None
            row["iv_rank"] = None

        # Cross-market spread & SGE term structure regime
        row["cross_spread"] = (
            round(float(sge_iv) - float(shfe_iv), 2)
            if (sge_iv is not None and shfe_iv is not None)
            else None
        )
        sge_1w = row.get("sge_1w")
        sge_3m = row.get("sge_3m")
        sge_1y = row.get("sge_1y")
        if sge_1y is not None and sge_1w is not None:
            slope = round(float(sge_1y) - float(sge_1w), 2)
        elif sge_3m is not None and sge_iv is not None:
            slope = round(float(sge_3m) - float(sge_iv), 2)
        else:
            slope = None
        row["term_slope"] = slope
        if slope is None:
            row["term_regime"] = ""
        elif slope >= 0.5:
            row["term_regime"] = "Contango"
        elif slope <= -0.5:
            row["term_regime"] = "Backwardation"
        else:
            row["term_regime"] = "Flat"

        # 1D / 5D / 20D IV changes (in pp)
        def delta_val(field: str, lag: int) -> float | None:
            if i < lag:
                return None
            cur_v = row.get(field)
            prev_v = rows[i - lag].get(field)
            if cur_v is None or prev_v is None:
                return None
            return round(float(cur_v) - float(prev_v), 2)

        row["shfe_iv_change_1d"] = delta_val("shfe_iv", 1)
        row["shfe_iv_change_5d"] = delta_val("shfe_iv", 5)
        row["shfe_iv_change_20d"] = delta_val("shfe_iv", 20)
        row["sge_iv_change_1d"] = delta_val("sge_iv", 1)
        row["sge_iv_change_5d"] = delta_val("sge_iv", 5)
        row["sge_iv_change_20d"] = delta_val("sge_iv", 20)

        # Data quality & anomaly flagging
        missing: list[str] = []
        flags: list[str] = []
        if shfe_iv is None:
            missing.append("shfe_iv")
            flags.append("shfe_missing")
        if sge_iv is None:
            missing.append("sge_iv")
            flags.append("sge_missing")
        if row["spot_change_1d_pct"] is not None and abs(row["spot_change_1d_pct"]) >= 6.0:
            flags.append("spot_jump")
        if row["shfe_iv_change_1d"] is not None and abs(row["shfe_iv_change_1d"]) >= 8.0:
            flags.append("shfe_iv_jump")
        if row["sge_iv_change_1d"] is not None and abs(row["sge_iv_change_1d"]) >= 8.0:
            flags.append("sge_iv_jump")
        if i >= 1 and (parsed_dates[i] - parsed_dates[i - 1]).days > 11:
            flags.append("date_gap")

        row["missing_fields"] = "|".join(missing)
        row["anomaly_flags"] = "|".join(flags)
        if any(f.endswith("_jump") for f in flags):
            row["quality_status"] = "异常跳变"
        elif missing:
            row["quality_status"] = "缺失字段"
        elif "date_gap" in flags:
            row["quality_status"] = "日期缺口"
        else:
            row["quality_status"] = "正常"

        # Signal engine with explainability
        shfe_5d = row["shfe_iv_change_5d"]
        sge_5d = row["sge_iv_change_5d"]
        pct = row["iv_percentile"]

        shfe_spike = shfe_5d is not None and shfe_5d >= 3.0
        sge_spike = sge_5d is not None and sge_5d >= 3.0
        if shfe_spike or sge_spike:
            row["signal"] = "Risk alert"
            peak = max(v for v in (shfe_5d, sge_5d) if v is not None)
            row["signal_strength"] = "高" if peak >= 5.0 else "中"
            parts = []
            if shfe_spike:
                parts.append(f"SHFE 5日IV +{shfe_5d:.2f}pp")
            if sge_spike:
                parts.append(f"SGE 5日IV +{sge_5d:.2f}pp")
            row["signal_reason"] = f"{'、'.join(parts)}（≥3pp 预警阈值），短期波动率快速扩张，建议控制杠杆并观察 3-5 个交易日。"
        elif pct is not None and pct <= 20.0:
            row["signal"] = "Watch buy"
            row["signal_strength"] = "高" if pct <= 10.0 else "中"
            trend_note = (
                "现货位于 MA20 上方"
                if (row["ma20"] is not None and spot >= row["ma20"])
                else "现货尚未站稳 MA20" if row["ma20"] is not None else "等待趋势确认"
            )
            row["signal_reason"] = f"SHFE IV 分位 {pct:.1f}%（≤20% 低波区间），{trend_note}，建议纳入买入观察（周期 10-20 日）。"
        elif pct is not None and pct >= 80.0 and (
            (sge_5d is not None and sge_5d <= -2.0)
            or (sge_5d is None and shfe_5d is not None and shfe_5d <= -2.0)
        ):
            row["signal"] = "Reduce"
            row["signal_strength"] = "高" if pct >= 90.0 else "中"
            drop_txt = f"SGE 5日IV {sge_5d:+.2f}pp" if sge_5d is not None else f"SHFE 5日IV {shfe_5d:+.2f}pp"
            row["signal_reason"] = f"SHFE IV 分位 {pct:.1f}%（≥80% 高波区）且 {drop_txt}（≤-2pp 动能回落），建议逢高减仓或锁定利润。"
        else:
            row["signal"] = "Neutral"
            row["signal_strength"] = "低"
            pct_txt = f"分位 {pct:.1f}%" if pct is not None else "分位待计算"
            row["signal_reason"] = f"当前 {pct_txt}，未触发 Risk alert / Watch buy / Reduce 阈值，维持常规跟踪。"

    # Forward returns (20D and 60D) for signal backtest accountability
    n = len(rows)
    for i, row in enumerate(rows):
        base = float(row["spot"])
        row["fwd_ret_20d"] = round((float(rows[i + 20]["spot"]) / base - 1.0) * 100.0, 2) if (i + 20 < n and base > 0) else None
        row["fwd_ret_60d"] = round((float(rows[i + 60]["spot"]) / base - 1.0) * 100.0, 2) if (i + 60 < n and base > 0) else None

    return rows


def build_signal_stats(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Compute discrete signal episode stats and last 5 occurrences per signal type."""
    by_type: dict[str, list[dict[str, Any]]] = {"Watch buy": [], "Risk alert": [], "Reduce": [], "Neutral": []}
    episodes: dict[str, list[dict[str, Any]]] = {"Watch buy": [], "Risk alert": [], "Reduce": []}
    last_idx: dict[str, int] = {}

    for i, row in enumerate(rows):
        sig = row["signal"]
        if sig in by_type:
            by_type[sig].append(row)
        if sig in episodes:
            prev_i = last_idx.get(sig, -999)
            prev_sig = rows[i - 1]["signal"] if i > 0 else None
            # Count as a new episode if signal changed or >= 10 trading days since last recorded episode start
            if prev_sig != sig or (i - prev_i) >= 10:
                episodes[sig].append(
                    {
                        "date": row["date"],
                        "spot": row["spot"],
                        "shfe_iv": row["shfe_iv"],
                        "sge_iv": row["sge_iv"],
                        "iv_percentile": row["iv_percentile"],
                        "signal_strength": row["signal_strength"],
                        "signal_reason": row["signal_reason"],
                        "fwd_ret_20d": row["fwd_ret_20d"],
                        "fwd_ret_60d": row["fwd_ret_60d"],
                    }
                )
                last_idx[sig] = i

    summary: dict[str, Any] = {}
    for sig, evs in episodes.items():
        r20 = [e["fwd_ret_20d"] for e in evs if e["fwd_ret_20d"] is not None]
        r60 = [e["fwd_ret_60d"] for e in evs if e["fwd_ret_60d"] is not None]
        summary[sig] = {
            "total_days": len(by_type[sig]),
            "episode_count": len(evs),
            "avg_fwd_20d": round(sum(r20) / len(r20), 2) if r20 else None,
            "avg_fwd_60d": round(sum(r60) / len(r60), 2) if r60 else None,
            "win_rate_20d": round(sum(x > 0 for x in r20) / len(r20) * 100.0, 1) if r20 else None,
            "win_rate_60d": round(sum(x > 0 for x in r60) / len(r60) * 100.0, 1) if r60 else None,
            "recent_5": list(reversed(evs[-5:])),
        }
    return summary


def build_quality_summary(rows: list[dict[str, Any]], duplicates: int, warnings: list[str]) -> dict[str, Any]:
    shfe_days = sum(1 for r in rows if r.get("shfe_iv") is not None)
    sge_days = sum(1 for r in rows if r.get("sge_iv") is not None)
    missing_iv = sum(1 for r in rows if r.get("shfe_iv") is None or r.get("sge_iv") is None)
    anomalies = sum(1 for r in rows if r.get("quality_status") == "异常跳变")
    gaps = sum(1 for r in rows if "date_gap" in str(r.get("anomaly_flags", "")))
    return {
        "total_rows": len(rows),
        "date_start": rows[0]["date"] if rows else None,
        "date_end": rows[-1]["date"] if rows else None,
        "shfe_days": shfe_days,
        "sge_days": sge_days,
        "market_date_diff": abs(shfe_days - sge_days),
        "missing_iv_count": missing_iv,
        "duplicate_count": duplicates,
        "anomaly_jump_count": anomalies,
        "date_gap_count": gaps,
        "validation_status": "通过" if (anomalies == 0 and missing_iv == 0) else "存在提示项",
        "warnings": warnings,
    }


def read_existing_history() -> tuple[list[dict[str, Any]], int]:
    if not HISTORY_PATH.exists():
        return [], 0
    with HISTORY_PATH.open(newline="", encoding="utf-8") as handle:
        return normalize(list(csv.DictReader(handle)))


def read_existing_latest_term_structure() -> dict[str, Any]:
    if not LATEST_PATH.exists():
        return {}
    try:
        return json.loads(LATEST_PATH.read_text(encoding="utf-8")).get("term_structure") or {}
    except Exception:
        return {}


def update_run_history(entry: dict[str, Any]) -> list[dict[str, Any]]:
    history: list[dict[str, Any]] = []
    if RUN_HISTORY_PATH.exists():
        try:
            loaded = json.loads(RUN_HISTORY_PATH.read_text(encoding="utf-8"))
            if isinstance(loaded, list):
                history = loaded
        except Exception:
            history = []
    if not history and LATEST_PATH.exists():
        try:
            loaded = json.loads(LATEST_PATH.read_text(encoding="utf-8")).get("run_history")
            if isinstance(loaded, list):
                history = loaded
        except Exception:
            history = []
    history.insert(0, entry)
    history = history[:30]
    RUN_HISTORY_PATH.write_text(json.dumps(history, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return history


def resolve_github_run_url() -> str | None:
    explicit = os.getenv("GITHUB_RUN_URL")
    if explicit:
        return explicit
    server = os.getenv("GITHUB_SERVER_URL")
    repo = os.getenv("GITHUB_REPOSITORY")
    run_id = os.getenv("GITHUB_RUN_ID")
    if server and repo and run_id:
        return f"{server}/{repo}/actions/runs/{run_id}"
    return None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-url", default=os.getenv("GOLD_DATA_URL"), help="Optional remote CSV or JSON endpoint")
    parser.add_argument("--input", type=Path, help="Local incoming JSON or CSV file")
    parser.add_argument("--replace-history", action="store_true", help="Replace existing history instead of merging (used for clean backfill)")
    args = parser.parse_args()

    if not args.source_url and not args.input:
        print("Provide --input or GOLD_DATA_URL.", file=sys.stderr)
        return 2

    input_path = args.input
    # If invoked with --input data/incoming.csv and sibling incoming.json exists from the same fetch, prefer the richer JSON
    if input_path and input_path.suffix.lower() == ".csv":
        sibling_json = input_path.with_suffix(".json")
        if sibling_json.exists() and abs(sibling_json.stat().st_mtime - input_path.stat().st_mtime) <= 120:
            input_path = sibling_json

    source = str(input_path) if input_path else str(args.source_url)
    now_iso = datetime.now(timezone.utc).isoformat()
    run_url = resolve_github_run_url()

    try:
        raw_text = input_path.read_text(encoding="utf-8-sig") if input_path else fetch_text(str(args.source_url))
        raw_rows, meta = parse_payload(raw_text, source)
        incoming, dup_in = normalize(raw_rows)
        warnings = list(meta.get("warnings") or [])

        # The fetch payload states which day this run is for; manual imports
        # without that metadata keep the previous behaviour.
        as_of = str((meta.get("range") or {}).get("end") or (meta.get("market_status") or {}).get("date") or "")[:10]
        market_status = market_status_for_date(as_of) if as_of else None
        # Never fabricate or accept an observation dated on a market-closed day.
        incoming = [r for r in incoming if not is_market_closed(r["date"])]

        if args.replace_history:
            existing: list[dict[str, Any]] = []
            dup_ex = 0
        else:
            existing, dup_ex = read_existing_history()

        merged: dict[str, dict[str, Any]] = {r["date"]: r for r in existing}
        added_count = 0
        for row in incoming:
            if row["date"] in merged:
                merged[row["date"]] = merge_row(merged[row["date"]], row)
            else:
                merged[row["date"]] = row
                added_count += 1

        if not merged:
            raise ValueError("No valid gold observations available after merge.")

        if market_status and market_status["status"] != "market_closed":
            as_of_date = date.fromisoformat(as_of)
            if as_of_date.weekday() < 5 and as_of not in merged:
                # A normal trading day (including 无下午拍卖 days) with no data
                # for that day is a real update failure, not a closure.
                raise ValueError(f"No data for normal trading day {as_of}; update reported as failed.")

        rows = calculate([merged[k] for k in sorted(merged)])
        quality = build_quality_summary(rows, dup_in + dup_ex, warnings)
        signal_stats = build_signal_stats(rows)

        # Preserve or refresh term structure snapshot, always deriving 5D/20D comparison curves from full history
        prev_ts = read_existing_latest_term_structure()
        inc_ts = meta.get("term_structure") or {}
        term_structure: dict[str, Any] = {
            "sge_latest": inc_ts.get("sge_latest") or prev_ts.get("sge_latest"),
            "shfe_latest": inc_ts.get("shfe_latest") or prev_ts.get("shfe_latest"),
            "sge_comparisons": dict(inc_ts.get("sge_comparisons") or {}),
        }

        def curve_from_row(r: dict[str, Any]) -> dict[str, Any] | None:
            pts = []
            for lbl, col in [("1W", "sge_1w"), ("1M", "sge_iv"), ("3M", "sge_3m"), ("6M", "sge_6m"), ("1Y", "sge_1y")]:
                if r.get(col) is not None:
                    pts.append({"tenor": lbl, "atmf": r[col]})
            return {"date": r["date"], "points": pts} if pts else None

        sge_rows = [r for r in rows if r.get("sge_iv") is not None]
        if not term_structure.get("sge_latest") and sge_rows:
            term_structure["sge_latest"] = curve_from_row(sge_rows[-1])
        if not term_structure["sge_comparisons"].get("prev_5d") and len(sge_rows) >= 6:
            c5 = curve_from_row(sge_rows[-6])
            if c5:
                term_structure["sge_comparisons"]["prev_5d"] = c5
        if not term_structure["sge_comparisons"].get("prev_20d") and len(sge_rows) >= 21:
            c20 = curve_from_row(sge_rows[-21])
            if c20:
                term_structure["sge_comparisons"]["prev_20d"] = c20

        DATA_DIR.mkdir(parents=True, exist_ok=True)
        with HISTORY_PATH.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=FIELDS)
            writer.writeheader()
            writer.writerows({f: row.get(f) for f in FIELDS} for row in rows)

        run_entry = {
            "run_at": now_iso,
            "status": (
                "market_closed"
                if market_status and market_status["status"] == "market_closed"
                else "warning" if warnings else "success"
            ),
            "market_status": (
                {**market_status, "last_valid_date": rows[-1]["date"]} if market_status else None
            ),
            "fetched_rows": len(incoming),
            "added_rows": added_count,
            "total_rows": len(rows),
            "missing_iv_count": quality["missing_iv_count"],
            "anomaly_count": quality["anomaly_jump_count"],
            "latest_date": rows[-1]["date"],
            "latest_signal": rows[-1]["signal"],
            "duration_s": meta.get("duration_s"),
            "warnings": warnings[:5],
            "run_url": run_url,
        }
        run_history = update_run_history(run_entry)

        payload = {
            "schema_version": 2,
            "generated_at": now_iso,
            "source": "SHFE & SGE Official Daily Feeds",
            "latest": rows[-1],
            "market_status": run_entry["market_status"],
            "quality": quality,
            "term_structure": term_structure,
            "signal_stats": signal_stats,
            "run_history": run_history,
            "rows": rows,
        }
        LATEST_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        if market_status and market_status["note"]:
            print(market_status["note"] + f" Latest valid date: {rows[-1]['date']}.")
        print(
            f"Updated {len(rows)} rows ({rows[0]['date']}..{rows[-1]['date']}). "
            f"Added={added_count}, MissingIV={quality['missing_iv_count']}, Anomalies={quality['anomaly_jump_count']}, "
            f"Latest signal={rows[-1]['signal']}."
        )
        return 0
    except Exception as exc:  # noqa: BLE001
        update_run_history(
            {
                "run_at": now_iso,
                "status": "failed",
                "fetched_rows": 0,
                "added_rows": 0,
                "error": str(exc),
                "run_url": run_url,
            }
        )
        print(f"Daily update failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
