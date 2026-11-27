#!/usr/bin/env python3
"""Fetch SHFE gold data and SGE 1M ATMF IV into the dashboard input schema."""

from __future__ import annotations

import argparse
from io import StringIO
import os
import sys
from datetime import datetime
from pathlib import Path

import akshare as ak
import pandas as pd
import requests


ROOT = Path(__file__).resolve().parent
OUTPUT = ROOT / "data" / "incoming.csv"
SGE_IV_URL = os.getenv("SGE_IV_URL", "https://www.sge.com.cn/sjzx/goldoptionsqxcx")


def find_column(frame: pd.DataFrame, candidates: tuple[str, ...]) -> str | None:
    for column in frame.columns:
        text = str(column).lower()
        if any(candidate.lower() in text for candidate in candidates):
            return column
    return None


def as_number(series: pd.Series) -> pd.Series:
    return pd.to_numeric(series.astype(str).str.replace(",", "", regex=False).str.replace("%", "", regex=False), errors="coerce")


def fetch_shfe(date: str) -> tuple[float, float]:
    # AKShare 1.20.31 renamed get_shfe_daily to futures_daily_shfe.
    daily_fetcher = getattr(ak, "futures_daily_shfe", None) or getattr(ak, "get_shfe_daily", None)
    if daily_fetcher is None:
        raise RuntimeError("Installed AKShare does not provide a SHFE daily-data interface")
    daily = daily_fetcher(date=date)
    contract_column = find_column(daily, ("合约代码", "合约", "contract", "symbol"))
    settle_column = find_column(daily, ("结算价", "settle"))
    volume_column = find_column(daily, ("成交量", "volume"))
    if not contract_column or not settle_column:
        raise RuntimeError(f"SHFE daily schema changed. Columns: {list(daily.columns)}")
    contracts = daily[contract_column].astype(str).str.lower()
    gold = daily[contracts.str.contains("au", na=False)].copy()
    if gold.empty:
        raise RuntimeError(f"No gold contracts found in SHFE response. Columns: {list(daily.columns)}")
    gold["settle_value"] = as_number(gold[settle_column])
    gold = gold[gold["settle_value"].notna() & (gold["settle_value"] > 0)]
    if gold.empty:
        raise RuntimeError("SHFE gold rows contain no valid settlement prices")
    if volume_column:
        gold["volume_value"] = as_number(gold[volume_column]).fillna(0)
        weights = gold["volume_value"].clip(lower=0)
        spot = float((gold["settle_value"] * weights).sum() / weights.sum()) if weights.sum() else float(gold["settle_value"].iloc[0])
    else:
        spot = float(gold["settle_value"].iloc[0])

    options = ak.option_vol_shfe(symbol="黄金期权", date=date)
    iv_column = find_column(options, ("隐含波动率", "implied volatility", "iv"))
    option_volume_column = find_column(options, ("成交量", "volume"))
    if not iv_column:
        raise RuntimeError(f"SHFE option IV schema changed. Columns: {list(options.columns)}")
    options["iv_value"] = as_number(options[iv_column]) * 100
    options = options[options["iv_value"].notna() & (options["iv_value"] > 0)]
    if options.empty:
        raise RuntimeError("SHFE gold option response contains no valid implied volatility")
    if option_volume_column:
        options["volume_value"] = as_number(options[option_volume_column]).fillna(0).clip(lower=0)
        weights = options["volume_value"]
        shfe_iv = float((options["iv_value"] * weights).sum() / weights.sum()) if weights.sum() else float(options["iv_value"].median())
    else:
        shfe_iv = float(options["iv_value"].median())
    return round(spot, 6), round(shfe_iv, 6)


def fetch_sge_iv() -> float:
    urls = [SGE_IV_URL]
    for fallback_url in (
        "https://www.sge.com.cn/sjzx/goldoptionsqxcx",
        "https://www.sge.com.cn/h5_sjzx/goldoptionsqxcx",
    ):
        if fallback_url not in urls:
            urls.append(fallback_url)
    errors: list[str] = []
    for url in urls:
        try:
            response = requests.get(url, headers={"User-Agent": "gold-traceable-dashboard/1.0"}, timeout=30)
            response.raise_for_status()
            tables = pd.read_html(StringIO(response.text))
            for table in tables:
                term_column = find_column(table, ("期限", "term"))
                atmf_column = find_column(table, ("ATMF",))
                if not term_column or not atmf_column:
                    continue
                one_month = table[table[term_column].astype(str).str.upper().str.contains("1M", na=False)].copy()
                if one_month.empty:
                    continue
                values = as_number(one_month[atmf_column]).dropna()
                if not values.empty:
                    return round(float(values.iloc[0]), 6)
            errors.append(f"{url}: no 1M ATMF row")
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{url}: {exc}")

    history_path = ROOT / "data" / "gold_iv_history.csv"
    if history_path.exists():
        history = pd.read_csv(history_path)
        iv_column = find_column(history, ("sge_iv", "sge 1m iv", "iv_sge"))
        if iv_column:
            values = as_number(history[iv_column]).dropna()
            if not values.empty:
                fallback = round(float(values.iloc[-1]), 6)
                print(f"Warning: SGE IV endpoint unavailable; using previous SGE IV {fallback:.4f}. Details: {'; '.join(errors)}", file=sys.stderr)
                return fallback
    raise RuntimeError(f"Unable to obtain SGE 1M ATMF IV. Details: {'; '.join(errors)}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--date", default=datetime.now().strftime("%Y%m%d"), help="Trading date in YYYYMMDD")
    parser.add_argument("--output", type=Path, default=OUTPUT)
    args = parser.parse_args()
    spot, shfe_iv = fetch_shfe(args.date)
    sge_iv = fetch_sge_iv()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame([{"date": datetime.strptime(args.date, "%Y%m%d").strftime("%Y-%m-%d"), "spot": spot, "shfe_iv": shfe_iv, "sge_iv": sge_iv}]).to_csv(args.output, index=False)
    print(f"Fetched {args.date}. spot={spot:.4f}, shfe_iv={shfe_iv:.4f}, sge_iv={sge_iv:.4f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
