#!/usr/bin/env python3
"""Fetch official SHFE gold futures/options IV and SGE OAu99.99 IV curve data.

Data sources:
- SHFE official daily JSON:
  - Futures: https://www.shfe.com.cn/data/tradedata/future/dailydata/kxYYYYMMDD.dat
  - Options: https://www.shfe.com.cn/data/tradedata/option/dailydata/kxYYYYMMDD.dat
- SGE official OTC gold option implied volatility curve:
  - Daily AJAX table: POST https://www.sge.com.cn/sjzx/goldForwardData
  - Historical Excel: GET https://www.sge.com.cn/graph/downloadExcelGoldForwards?start=...&end=...
"""

from __future__ import annotations

import argparse
import calendar
import csv
import json
import math
import os
import re
import sqlite3
import struct
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import requests
import urllib3
from bs4 import BeautifulSoup

try:
    from market_calendar import is_market_closed, market_status_for_date
except ImportError:  # imported as src.fetch_market_data from the repo root
    from src.market_calendar import is_market_closed, market_status_for_date

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data"
HISTORY_PATH = DATA_DIR / "gold_iv_history.csv"
INCOMING_CSV = DATA_DIR / "incoming.csv"
INCOMING_JSON = DATA_DIR / "incoming.json"

SHANGHAI_TZ = ZoneInfo("Asia/Shanghai")
SHFE_FUTURE_URL = "https://www.shfe.com.cn/data/tradedata/future/dailydata/kx{date}.dat"
SHFE_OPTION_URL = "https://www.shfe.com.cn/data/tradedata/option/dailydata/kx{date}.dat"
SGE_AJAX_URL = os.getenv("SGE_AJAX_URL", "https://www.sge.com.cn/sjzx/goldForwardData")
SGE_EXCEL_URL = os.getenv("SGE_EXCEL_URL", "https://www.sge.com.cn/graph/downloadExcelGoldForwards")
SGE_REFERER = "https://www.sge.com.cn/sjzx/goldoptionsqxcx"
ALLOW_SGE_INSECURE_TLS = os.getenv("SGE_ALLOW_INSECURE_TLS", "1").lower() not in ("0", "false", "no")

USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)

SGE_TENOR_ORDER = ("O/N", "1W", "2W", "1M", "2M", "3M", "6M", "9M", "1Y")
CORE_SGE_TENORS = ("1W", "1M", "3M", "6M", "1Y")


def to_float(raw: Any) -> float | None:
    if raw is None:
        return None
    text = str(raw).strip().replace(",", "").replace("%", "")
    if not text or text in ("-", "--", "nan", "None"):
        return None
    try:
        val = float(text)
        return val if math.isfinite(val) else None
    except ValueError:
        return None


def approx_shfe_au_option_expiry(underlying_id: str) -> date | None:
    """Approximate SHFE AU option expiration (5th-to-last weekday of prior month)."""
    s = underlying_id.strip().lower()
    m = re.fullmatch(r"au(\d{2})(\d{2})", s)
    if not m:
        return None
    yy = 2000 + int(m.group(1))
    mm = int(m.group(2))
    if not (1 <= mm <= 12):
        return None
    py, pm = (yy - 1, 12) if mm == 1 else (yy, mm - 1)
    last_day = calendar.monthrange(py, pm)[1]
    weekdays = [date(py, pm, d) for d in range(1, last_day + 1) if date(py, pm, d).weekday() < 5]
    return weekdays[-5] if len(weekdays) >= 5 else weekdays[-1]


def compute_shfe_30d_iv(trade_dt: date, sigma_rows: list[dict[str, Any]]) -> tuple[float | None, list[dict[str, Any]]]:
    """Compute constant-maturity 30D SHFE IV via total-variance interpolation.

    Excludes expiring series (DTE < 7 or OI == 0) to prevent expiry-day distortions.
    Also prefers liquid series (OI >= 300) when available to avoid thin serial-month noise.
    """
    all_points: list[dict[str, Any]] = []
    for row in sigma_rows:
        uid = str(row.get("INSTRUMENTID") or row.get("underlying_id") or "").strip().lower()
        if not re.fullmatch(r"au\d{4}", uid):
            continue
        sigma_raw = to_float(row.get("SIGMA") if "SIGMA" in row else row.get("sigma"))
        if sigma_raw is None or sigma_raw <= 0:
            continue
        # SHFE official JSON reports sigma in decimals (e.g. 0.2521 -> 25.21%).
        iv_pct = sigma_raw * 100.0 if sigma_raw < 3.0 else sigma_raw
        exp = approx_shfe_au_option_expiry(uid)
        if exp is None:
            continue
        dte = (exp - trade_dt).days
        vol = to_float(row.get("VOLUME") if "VOLUME" in row else row.get("volume")) or 0.0
        oi = to_float(row.get("OPENINTEREST") if "OPENINTEREST" in row else row.get("open_interest"))
        all_points.append(
            {
                "contract": uid,
                "expiry_est": exp.isoformat(),
                "dte": dte,
                "iv": round(iv_pct, 4),
                "volume": int(vol),
                "open_interest": int(oi) if oi is not None else None,
            }
        )

    all_points.sort(key=lambda item: item["dte"])
    active = [
        p for p in all_points
        if p["dte"] >= 7 and (p["open_interest"] is None or p["open_interest"] > 0)
    ]
    liquid = [
        p for p in active
        if (p["open_interest"] is None and int(p["contract"][-2:]) % 2 == 0)
        or (p["open_interest"] is not None and p["open_interest"] >= 300)
    ]
    candidates = liquid if liquid else active
    if not candidates:
        candidates = [p for p in all_points if p["dte"] > 0]
    if not candidates:
        return None, all_points

    below = [p for p in candidates if p["dte"] <= 30]
    above = [p for p in candidates if p["dte"] >= 30]
    if below and above:
        p1, p2 = below[-1], above[0]
        if p1["dte"] == p2["dte"]:
            iv30 = p1["iv"]
        else:
            v1 = (p1["iv"] / 100.0) ** 2 * (p1["dte"] / 365.0)
            v2 = (p2["iv"] / 100.0) ** 2 * (p2["dte"] / 365.0)
            weight = (30.0 - p1["dte"]) / (p2["dte"] - p1["dte"])
            v30 = v1 + weight * (v2 - v1)
            iv30 = math.sqrt(max(v30, 0.0) / (30.0 / 365.0)) * 100.0
    elif above:
        iv30 = above[0]["iv"]
    else:
        iv30 = candidates[-1]["iv"]

    return round(iv30, 4), [p for p in all_points if p["dte"] >= 0]


def compute_shfe_spot(future_rows: list[dict[str, Any]]) -> tuple[float | None, str | None, float | None]:
    """Compute volume-weighted AU futures settlement price and identify dominant contract."""
    au_rows: list[dict[str, Any]] = []
    for row in future_rows:
        pid = str(row.get("PRODUCTID") or "").strip().lower()
        dm = str(row.get("DELIVERYMONTH") or "").strip()
        if not pid.startswith("au") or not dm.isdigit():
            continue
        settle = to_float(row.get("SETTLEMENTPRICE"))
        close = to_float(row.get("CLOSEPRICE"))
        vol = to_float(row.get("VOLUME")) or 0.0
        oi = to_float(row.get("OPENINTEREST")) or 0.0
        if settle is None or settle <= 0:
            continue
        au_rows.append(
            {
                "contract": f"au{dm}",
                "settle": settle,
                "close": close if close and close > 0 else settle,
                "volume": max(vol, 0.0),
                "oi": max(oi, 0.0),
            }
        )
    if not au_rows:
        return None, None, None
    dom = max(au_rows, key=lambda x: (x["volume"], x["oi"]))
    total_vol = sum(x["volume"] for x in au_rows)
    if total_vol > 0:
        spot = sum(x["settle"] * x["volume"] for x in au_rows) / total_vol
    else:
        spot = dom["settle"]
    return round(spot, 4), dom["contract"], round(dom["close"], 4)


_THREAD_LOCAL = threading.local()


def get_session() -> requests.Session:
    sess = getattr(_THREAD_LOCAL, "session", None)
    if sess is None:
        sess = requests.Session()
        adapter = requests.adapters.HTTPAdapter(pool_connections=4, pool_maxsize=4)
        sess.mount("https://", adapter)
        sess.mount("http://", adapter)
        sess.headers.update({"User-Agent": USER_AGENT, "Accept-Encoding": "gzip, deflate"})
        _THREAD_LOCAL.session = sess
    return sess


def reset_session() -> None:
    sess = getattr(_THREAD_LOCAL, "session", None)
    if sess is not None:
        try:
            sess.close()
        except Exception:
            pass
        _THREAD_LOCAL.session = None


def http_request_with_retry(
    method: str,
    url: str,
    *,
    headers: dict[str, str] | None = None,
    data: dict[str, Any] | None = None,
    timeout: int | tuple[int, int] = (25, 45),
    retries: int = 3,
    allow_insecure_tls: bool = False,
    warnings: list[str] | None = None,
) -> requests.Response | None:
    """Execute an HTTP request with keep-alive Session, retry/backoff, and TLS fallback on expired host cert."""
    verify_tls = True
    last_err: Exception | None = None
    for attempt in range(1, retries + 1):
        try:
            sess = get_session()
            resp = sess.request(
                method,
                url,
                headers=headers,
                data=data,
                timeout=timeout,
                verify=verify_tls,
            )
            if resp.status_code == 404:
                return resp
            if resp.status_code >= 500:
                last_err = RuntimeError(f"HTTP {resp.status_code} for {url}")
                time.sleep(min(2.0 * attempt, 6.0))
                continue
            return resp
        except requests.exceptions.SSLError as exc:
            last_err = exc
            reset_session()
            if allow_insecure_tls and verify_tls and "CERTIFICATE_VERIFY_FAILED" in str(exc):
                urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
                verify_tls = False
                msg = f"TLS certificate verification failed for {url}; retrying public market data endpoint without TLS verify."
                if warnings is not None and msg not in warnings:
                    warnings.append(msg)
                print(f"Warning: {msg}", file=sys.stderr)
                continue
            time.sleep(min(1.5 * attempt, 5.0))
        except requests.RequestException as exc:
            last_err = exc
            reset_session()
            time.sleep(min(1.5 * attempt, 5.0))
    if last_err:
        raise last_err
    return None


def fetch_shfe_day(trade_dt: date, warnings: list[str]) -> dict[str, Any] | None:
    """Fetch one day of official SHFE gold futures and option sigma data."""
    ymd = trade_dt.strftime("%Y%m%d")
    fut_url = SHFE_FUTURE_URL.format(date=ymd)
    opt_url = SHFE_OPTION_URL.format(date=ymd)
    headers = {"Referer": "https://www.shfe.com.cn/statements/dataview.html"}

    rf = http_request_with_retry("GET", fut_url, headers=headers, timeout=(25, 35), retries=3, warnings=warnings)
    if rf is None or rf.status_code == 404:
        return None
    try:
        fut_json = rf.json()
    except ValueError:
        return None
    spot, spot_contract, spot_close = compute_shfe_spot(fut_json.get("o_curinstrument") or [])
    if spot is None:
        return None

    shfe_iv: float | None = None
    shfe_curve: list[dict[str, Any]] = []
    try:
        ro = http_request_with_retry("GET", opt_url, headers=headers, timeout=(25, 50), retries=3, warnings=warnings)
        if ro is not None and ro.status_code == 200:
            opt_json = ro.json()
            shfe_iv, shfe_curve = compute_shfe_30d_iv(trade_dt, opt_json.get("o_cursigma") or [])
    except Exception as exc:  # noqa: BLE001
        warnings.append(f"SHFE option fetch failed for {trade_dt.isoformat()}: {exc}")

    return {
        "date": trade_dt.isoformat(),
        "spot": spot,
        "spot_contract": spot_contract,
        "spot_close": spot_close,
        "shfe_iv": shfe_iv,
        "shfe_term_structure": shfe_curve,
    }


def load_shfe_from_sqlite(sqlite_path: Path, start_dt: date, end_dt: date) -> dict[str, dict[str, Any]]:
    """Load verified SHFE historical archive from local SQLite database."""
    con = sqlite3.connect(f"file:{sqlite_path}?mode=ro", uri=True)
    cur = con.cursor()
    s_ymd, e_ymd = start_dt.strftime("%Y%m%d"), end_dt.strftime("%Y%m%d")

    futures_by_date: dict[str, list[dict[str, Any]]] = {}
    for td, rj in cur.execute(
        "SELECT trade_date, row_json FROM future WHERE trade_date BETWEEN ? AND ? ORDER BY trade_date",
        (s_ymd, e_ymd),
    ):
        futures_by_date.setdefault(td, []).append(json.loads(rj))

    # Aggregate option volume & OI per (trade_date, underlying_id) for accurate liquid filtering
    oi_by_date_uid: dict[tuple[str, str], tuple[float, float]] = {}
    for td, rj in cur.execute(
        "SELECT trade_date, row_json FROM option_row WHERE trade_date BETWEEN ? AND ?",
        (s_ymd, e_ymd),
    ):
        r = json.loads(rj)
        uid = str(r.get("UNDERLYINGINSTRID") or "").strip().lower()
        if not uid:
            continue
        vol = to_float(r.get("VOLUME")) or 0.0
        oi = to_float(r.get("OPENINTEREST")) or 0.0
        prev_v, prev_oi = oi_by_date_uid.get((td, uid), (0.0, 0.0))
        oi_by_date_uid[(td, uid)] = (prev_v + vol, prev_oi + oi)

    sigmas_by_date: dict[str, list[dict[str, Any]]] = {}
    for td, uid, sig in cur.execute(
        "SELECT trade_date, underlying_id, sigma FROM option_sigma WHERE trade_date BETWEEN ? AND ? ORDER BY trade_date, underlying_id",
        (s_ymd, e_ymd),
    ):
        ul = str(uid or "").strip().lower()
        vol, oi = oi_by_date_uid.get((td, ul), (0.0, None))
        sigmas_by_date.setdefault(td, []).append(
            {
                "INSTRUMENTID": ul,
                "SIGMA": sig,
                "VOLUME": vol,
                "OPENINTEREST": oi,
            }
        )
    con.close()

    results: dict[str, dict[str, Any]] = {}
    for td, frows in sorted(futures_by_date.items()):
        dt = datetime.strptime(td, "%Y%m%d").date()
        spot, contract, close = compute_shfe_spot(frows)
        if spot is None:
            continue
        shfe_iv, curve = compute_shfe_30d_iv(dt, sigmas_by_date.get(td, []))
        results[dt.isoformat()] = {
            "date": dt.isoformat(),
            "spot": spot,
            "spot_contract": contract,
            "spot_close": close,
            "shfe_iv": shfe_iv,
            "shfe_term_structure": curve,
        }
    return results


# --- Pure-Python OLE2 + BIFF8 (.xls) parser for SGE official Excel downloads ---

def _read_ole_workbook_stream(data: bytes) -> bytes:
    if len(data) < 512 or data[:8] != b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1":
        raise ValueError("Payload is not a valid OLE2 .xls file")
    sec_shift = struct.unpack_from("<H", data, 30)[0]
    sec_size = 1 << sec_shift
    dir_start = struct.unpack_from("<i", data, 48)[0]
    difat = list(struct.unpack_from("<109i", data, 76))
    difat_sec = struct.unpack_from("<i", data, 68)[0]

    def sec_off(s: int) -> int:
        return (s + 1) * sec_size

    while difat_sec >= 0:
        off = sec_off(difat_sec)
        vals = struct.unpack_from(f"<{sec_size // 4}i", data, off)
        difat.extend(vals[:-1])
        difat_sec = vals[-1]

    fat: list[int] = []
    for s in difat:
        if s < 0:
            continue
        off = sec_off(s)
        fat.extend(struct.unpack_from(f"<{sec_size // 4}i", data, off))

    def read_chain(start: int) -> bytes:
        out = bytearray()
        cur = start
        seen: set[int] = set()
        while cur >= 0 and cur not in seen and cur < len(fat):
            seen.add(cur)
            off = sec_off(cur)
            out.extend(data[off : off + sec_size])
            cur = fat[cur]
        return bytes(out)

    dir_bytes = read_chain(dir_start)
    for i in range(0, len(dir_bytes), 128):
        entry = dir_bytes[i : i + 128]
        if len(entry) < 128:
            break
        name_len = struct.unpack_from("<H", entry, 64)[0]
        if name_len < 2:
            continue
        name = entry[: name_len - 2].decode("utf-16le", errors="ignore")
        if name in ("Workbook", "Book"):
            start_sec = struct.unpack_from("<i", entry, 116)[0]
            size = struct.unpack_from("<I", entry, 120)[0]
            return read_chain(start_sec)[:size]
    raise ValueError("Workbook stream missing from SGE .xls file")


def _decode_rk(rk: int) -> float:
    is_div100 = bool(rk & 1)
    is_int = bool(rk & 2)
    if is_int:
        val = float((rk - 0x100000000) >> 2) if (rk & 0x80000000) else float(rk >> 2)
    else:
        raw = struct.pack("<Q", (rk & 0xFFFFFFFC) << 32)
        val = struct.unpack("<d", raw)[0]
    return val / 100.0 if is_div100 else val


def parse_biff8_rows(xls_bytes: bytes) -> list[list[Any]]:
    wb = _read_ole_workbook_stream(xls_bytes)
    pos = 0
    recs: list[tuple[int, list[bytes]]] = []
    while pos + 4 <= len(wb):
        rtype, rlen = struct.unpack_from("<HH", wb, pos)
        pos += 4
        payload = wb[pos : pos + rlen]
        pos += rlen
        if rtype == 0x003C and recs:
            recs[-1][1].append(payload)
        else:
            recs.append((rtype, [payload]))

    sst: list[str] = []
    for rtype, chunks in recs:
        if rtype != 0x00FC:
            continue
        ci, off = 0, 8

        def read_bytes(n: int) -> bytes:
            nonlocal ci, off
            out = bytearray()
            while len(out) < n:
                rem = len(chunks[ci]) - off
                take = min(n - len(out), rem)
                out.extend(chunks[ci][off : off + take])
                off += take
                if off >= len(chunks[ci]) and ci + 1 < len(chunks):
                    ci += 1
                    off = 0
            return bytes(out)

        _, unique = struct.unpack_from("<II", chunks[0], 0)
        for _ in range(unique):
            if off >= len(chunks[ci]):
                ci += 1
                off = 0
            nchars = struct.unpack("<H", read_bytes(2))[0]
            flags = read_bytes(1)[0]
            is_utf16 = bool(flags & 0x01)
            has_ext = bool(flags & 0x04)
            has_rich = bool(flags & 0x08)
            rt_runs = struct.unpack("<H", read_bytes(2))[0] if has_rich else 0
            ext_sz = struct.unpack("<I", read_bytes(4))[0] if has_ext else 0
            chars: list[str] = []
            rem_chars = nchars
            while rem_chars > 0:
                if off >= len(chunks[ci]):
                    ci += 1
                    off = 0
                    is_utf16 = bool(chunks[ci][0] & 0x01)
                    off = 1
                avail = len(chunks[ci]) - off
                if is_utf16:
                    take_chars = min(rem_chars, avail // 2)
                    chars.append(chunks[ci][off : off + take_chars * 2].decode("utf-16le", errors="replace"))
                    off += take_chars * 2
                else:
                    take_chars = min(rem_chars, avail)
                    chars.append(chunks[ci][off : off + take_chars].decode("latin1", errors="replace"))
                    off += take_chars
                rem_chars -= take_chars
            if rt_runs:
                read_bytes(rt_runs * 4)
            if ext_sz:
                read_bytes(ext_sz)
            sst.append("".join(chars))

    cells: dict[tuple[int, int], Any] = {}
    for rtype, chunks in recs:
        p = b"".join(chunks)
        if rtype == 0x00FD:
            r, c, _, idx = struct.unpack_from("<HHHI", p, 0)
            cells[(r, c)] = sst[idx] if idx < len(sst) else ""
        elif rtype == 0x0203:
            r, c, _, val = struct.unpack_from("<HHHd", p, 0)
            cells[(r, c)] = val
        elif rtype == 0x027E:
            r, c, _, rk = struct.unpack_from("<HHHI", p, 0)
            cells[(r, c)] = _decode_rk(rk)
        elif rtype == 0x00BD:
            r, c1 = struct.unpack_from("<HH", p, 0)
            c2 = struct.unpack_from("<H", p, len(p) - 2)[0]
            for j in range(c2 - c1 + 1):
                _, rk = struct.unpack_from("<HI", p, 4 + j * 6)
                cells[(r, c1 + j)] = _decode_rk(rk)
        elif rtype == 0x0204:
            r, c, _, n = struct.unpack_from("<HHHH", p, 0)
            cells[(r, c)] = p[8 : 8 + n].decode("latin1", errors="replace")

    if not cells:
        return []
    max_r = max(r for r, _ in cells)
    max_c = max(c for _, c in cells)
    return [[cells.get((r, c), "") for c in range(max_c + 1)] for r in range(max_r + 1)]


def parse_sge_table_rows(raw_rows: list[list[Any]]) -> dict[str, dict[str, Any]]:
    """Convert raw SGE gold option IV rows into per-date term structure + skew dicts."""
    if not raw_rows:
        return {}
    header = [str(c).strip().lower() for c in raw_rows[0]]

    def col_idx(*keys: str) -> int | None:
        for i, h in enumerate(header):
            if any(k in h for k in keys):
                return i
        return None

    i_date = col_idx("日期", "date")
    i_prod = col_idx("品种", "product", "symbol")
    i_tenor = col_idx("期限", "term", "tenor")
    i_atmf = col_idx("atmf")
    i_c25 = col_idx("25d call", "25d_call")
    i_p25 = col_idx("25d put", "25d_put")
    i_c10 = col_idx("10d call", "10d_call")
    i_p10 = col_idx("10d put", "10d_put")
    if i_date is None or i_tenor is None or i_atmf is None:
        return {}

    by_date: dict[str, dict[str, dict[str, Any]]] = {}
    for row in raw_rows[1:]:
        if len(row) <= max(i_date, i_tenor, i_atmf):
            continue
        dt_str = str(row[i_date]).strip()[:10]
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", dt_str):
            continue
        if i_prod is not None:
            prod = str(row[i_prod]).strip().lower()
            if prod and "au" not in prod:
                continue
        tenor = str(row[i_tenor]).strip().upper()
        atmf = to_float(row[i_atmf])
        if atmf is None or atmf <= 0:
            continue
        c25 = to_float(row[i_c25]) if i_c25 is not None and i_c25 < len(row) else None
        p25 = to_float(row[i_p25]) if i_p25 is not None and i_p25 < len(row) else None
        c10 = to_float(row[i_c10]) if i_c10 is not None and i_c10 < len(row) else None
        p10 = to_float(row[i_p10]) if i_p10 is not None and i_p10 < len(row) else None
        rr25 = round(c25 - p25, 4) if (c25 is not None and p25 is not None) else None
        bf25 = round((c25 + p25) / 2.0 - atmf, 4) if (c25 is not None and p25 is not None) else None
        rr10 = round(c10 - p10, 4) if (c10 is not None and p10 is not None) else None
        bf10 = round((c10 + p10) / 2.0 - atmf, 4) if (c10 is not None and p10 is not None) else None
        by_date.setdefault(dt_str, {})[tenor] = {
            "tenor": tenor,
            "atmf": round(atmf, 4),
            "call_25d": round(c25, 4) if c25 is not None else None,
            "put_25d": round(p25, 4) if p25 is not None else None,
            "call_10d": round(c10, 4) if c10 is not None else None,
            "put_10d": round(p10, 4) if p10 is not None else None,
            "rr_25d": rr25,
            "bf_25d": bf25,
            "rr_10d": rr10,
            "bf_10d": bf10,
        }

    out: dict[str, dict[str, Any]] = {}
    for dt_str, tenor_map in sorted(by_date.items()):
        ordered_curve = [tenor_map[t] for t in SGE_TENOR_ORDER if t in tenor_map]
        for t, v in tenor_map.items():
            if t not in SGE_TENOR_ORDER:
                ordered_curve.append(v)
        m1 = tenor_map.get("1M") or {}
        out[dt_str] = {
            "sge_iv": m1.get("atmf"),
            "sge_1w": (tenor_map.get("1W") or {}).get("atmf"),
            "sge_3m": (tenor_map.get("3M") or {}).get("atmf"),
            "sge_6m": (tenor_map.get("6M") or {}).get("atmf"),
            "sge_1y": (tenor_map.get("1Y") or {}).get("atmf"),
            "sge_1m_rr25": m1.get("rr_25d"),
            "sge_1m_bf25": m1.get("bf_25d"),
            "sge_curve": ordered_curve,
        }
    return out


def fetch_sge_range(start_dt: date, end_dt: date, warnings: list[str], *, local_xls: Path | None = None) -> dict[str, dict[str, Any]]:
    """Fetch SGE gold option IV curve for [start_dt, end_dt].

    Uses official AJAX endpoint for short windows (<= 10 days) and official Excel export for wider backfills,
    with automatic fallback between the two. Never fabricates or copies stale SGE values on failure.
    """
    if local_xls and local_xls.exists():
        raw = parse_biff8_rows(local_xls.read_bytes())
        parsed = parse_sge_table_rows(raw)
        return {k: v for k, v in parsed.items() if start_dt.isoformat() <= k <= end_dt.isoformat()}

    span_days = (end_dt - start_dt).days
    headers = {"Referer": SGE_REFERER, "X-Requested-With": "XMLHttpRequest"}

    # 1) Try official Excel export first for multi-day ranges (> 4 days) — single request covers years!
    if span_days > 4:
        try:
            url = f"{SGE_EXCEL_URL}?start={start_dt.isoformat()}&end={end_dt.isoformat()}"
            resp = http_request_with_retry(
                "GET",
                url,
                headers={"Referer": SGE_REFERER},
                timeout=45,
                retries=3,
                allow_insecure_tls=ALLOW_SGE_INSECURE_TLS,
                warnings=warnings,
            )
            if resp is not None and resp.status_code == 200 and resp.content[:8] == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1":
                raw = parse_biff8_rows(resp.content)
                parsed = parse_sge_table_rows(raw)
                if parsed:
                    return {k: v for k, v in parsed.items() if start_dt.isoformat() <= k <= end_dt.isoformat()}
        except Exception as exc:  # noqa: BLE001
            warnings.append(f"SGE Excel export failed ({exc}); falling back to AJAX pagination.")

    # 2) Use official AJAX table POST /sjzx/goldForwardData
    all_raw_rows: list[list[str]] = []
    max_pages = min(max((span_days // 2) + 3, 2), 25)
    for page in range(1, max_pages + 1):
        try:
            resp = http_request_with_retry(
                "POST",
                SGE_AJAX_URL,
                headers=headers,
                data={"start": start_dt.isoformat(), "end": end_dt.isoformat(), "pagesize": str(page)},
                timeout=25,
                retries=3,
                allow_insecure_tls=ALLOW_SGE_INSECURE_TLS,
                warnings=warnings,
            )
            if resp is None or resp.status_code != 200:
                break
            soup = BeautifulSoup(resp.text, "lxml")
            page_rows = [
                [c.get_text(strip=True) for c in tr.find_all(["th", "td"])]
                for tr in soup.find_all("tr")
            ]
            page_rows = [r for r in page_rows if r]
            if len(page_rows) <= 1:
                break
            if not all_raw_rows:
                all_raw_rows.extend(page_rows)
            else:
                all_raw_rows.extend(page_rows[1:])
            # Stop early if the oldest date on this page is already <= start_dt
            dates_on_page = [r[0][:10] for r in page_rows[1:] if r and re.fullmatch(r"\d{4}-\d{2}-\d{2}", r[0][:10])]
            if not dates_on_page or min(dates_on_page) <= start_dt.isoformat():
                break
            if len(page_rows) - 1 < 10:
                break
        except Exception as exc:  # noqa: BLE001
            warnings.append(f"SGE AJAX page {page} failed: {exc}")
            break

    parsed = parse_sge_table_rows(all_raw_rows)
    return {k: v for k, v in parsed.items() if start_dt.isoformat() <= k <= end_dt.isoformat()}


def parse_date_arg(text: str) -> date:
    clean = text.strip().replace("/", "-")
    if re.fullmatch(r"\d{8}", clean):
        return datetime.strptime(clean, "%Y%m%d").date()
    return datetime.strptime(clean, "%Y-%m-%d").date()


def weekdays_between(start_dt: date, end_dt: date) -> list[date]:
    days: list[date] = []
    cur = start_dt
    while cur <= end_dt:
        if cur.weekday() < 5:
            days.append(cur)
        cur += timedelta(days=1)
    return days


def detect_default_start_date(end_dt: date, max_backfill_days: int) -> date:
    """Resume from the latest date in gold_iv_history.csv (re-checking last 2 days to heal SGE delays)."""
    if HISTORY_PATH.exists():
        try:
            with HISTORY_PATH.open(newline="", encoding="utf-8") as handle:
                dates = [r.get("date", "")[:10] for r in csv.DictReader(handle) if r.get("date")]
            valid = sorted(d for d in dates if re.fullmatch(r"\d{4}-\d{2}-\d{2}", d))
            if valid:
                last_dt = parse_date_arg(valid[-1])
                # Re-check 2 calendar days before last_dt in case prior run had delayed SGE data
                candidate = max(last_dt - timedelta(days=2), end_dt - timedelta(days=max_backfill_days))
                return min(candidate, end_dt)
        except Exception:
            pass
    return end_dt - timedelta(days=min(max_backfill_days, 7))


def main() -> int:
    t0 = time.monotonic()
    today_cn = datetime.now(SHANGHAI_TZ).date()

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--date", help="Single trading date (YYYY-MM-DD or YYYYMMDD)")
    parser.add_argument("--start", help="Range start date (YYYY-MM-DD or YYYYMMDD)")
    parser.add_argument("--end", help="Range end date (YYYY-MM-DD or YYYYMMDD)")
    parser.add_argument("--max-backfill-days", type=int, default=65, help="Max calendar days to auto-backfill on daily run")
    parser.add_argument("--workers", type=int, default=3, help="Parallel workers for SHFE range fetch")
    parser.add_argument("--shfe-sqlite", type=Path, help="Optional verified local SHFE SQLite archive")
    parser.add_argument("--sge-xls", type=Path, help="Optional local SGE Excel archive (.xls)")
    parser.add_argument("--output-csv", type=Path, default=INCOMING_CSV)
    parser.add_argument("--output-json", type=Path, default=INCOMING_JSON)
    args = parser.parse_args()

    if args.date:
        start_dt = end_dt = parse_date_arg(args.date)
    else:
        end_dt = parse_date_arg(args.end) if args.end else today_cn
        start_dt = parse_date_arg(args.start) if args.start else detect_default_start_date(end_dt, args.max_backfill_days)

    if start_dt > end_dt:
        start_dt = end_dt

    warnings: list[str] = []
    shfe_by_date: dict[str, dict[str, Any]] = {}

    if args.shfe_sqlite and args.shfe_sqlite.exists():
        print(f"Loading SHFE historical archive from {args.shfe_sqlite} ({start_dt}..{end_dt})...", flush=True)
        shfe_by_date.update(load_shfe_from_sqlite(args.shfe_sqlite, start_dt, end_dt))
        sqlite_max = max(shfe_by_date) if shfe_by_date else None
    else:
        sqlite_max = None

    # Market-closed dates are not fetched and never get a fabricated row;
    # the last valid data is retained downstream instead.
    remaining_days = [
        d for d in weekdays_between(start_dt, end_dt)
        if not is_market_closed(d)
        and d.isoformat() not in shfe_by_date and (sqlite_max is None or d.isoformat() > sqlite_max)
    ]
    if remaining_days:
        print(f"Fetching SHFE official data for {len(remaining_days)} weekdays ({remaining_days[0]}..{remaining_days[-1]})...", flush=True)
        done_count = 0
        with ThreadPoolExecutor(max_workers=max(1, min(args.workers, len(remaining_days)))) as pool:
            futs = {pool.submit(fetch_shfe_day, d, warnings): d for d in remaining_days}
            for fut in as_completed(futs):
                d = futs[fut]
                done_count += 1
                try:
                    item = fut.result()
                    if item:
                        shfe_by_date[item["date"]] = item
                except Exception as exc:  # noqa: BLE001
                    warnings.append(f"SHFE fetch failed for {d.isoformat()}: {exc}")
                if done_count % 5 == 0 or done_count == len(remaining_days):
                    print(f"  SHFE progress: {done_count}/{len(remaining_days)} weekdays checked ({len(shfe_by_date)} trading days loaded)", flush=True)

    print(f"Fetching SGE official OAu99.99 IV curve ({start_dt}..{end_dt})...")
    sge_by_date: dict[str, dict[str, Any]] = {}
    try:
        sge_by_date = fetch_sge_range(start_dt, end_dt, warnings, local_xls=args.sge_xls)
    except Exception as exc:  # noqa: BLE001
        warnings.append(f"SGE fetch failed: {exc}")

    all_dates = sorted(set(shfe_by_date) | set(sge_by_date))
    rows: list[dict[str, Any]] = []
    latest_sge_curve: dict[str, Any] | None = None
    latest_shfe_curve: dict[str, Any] | None = None
    sge_curves_by_date: dict[str, list[dict[str, Any]]] = {}

    for dt_str in all_dates:
        if is_market_closed(dt_str):
            continue
        shfe = shfe_by_date.get(dt_str) or {}
        sge = sge_by_date.get(dt_str) or {}
        # Only emit a row if we have at least SHFE spot/IV (the primary trading-day anchor)
        if not shfe.get("spot"):
            continue
        has_sge = sge.get("sge_iv") is not None
        source_label = "SHFE+SGE Official" if has_sge else "SHFE Official (SGE Missing)"
        row = {
            "date": dt_str,
            "spot": shfe.get("spot"),
            "spot_contract": shfe.get("spot_contract") or "",
            "shfe_iv": shfe.get("shfe_iv"),
            "sge_iv": sge.get("sge_iv"),
            "sge_1w": sge.get("sge_1w"),
            "sge_3m": sge.get("sge_3m"),
            "sge_6m": sge.get("sge_6m"),
            "sge_1y": sge.get("sge_1y"),
            "sge_1m_rr25": sge.get("sge_1m_rr25"),
            "sge_1m_bf25": sge.get("sge_1m_bf25"),
            "data_source": source_label,
            "market_note": market_status_for_date(dt_str)["note"],
        }
        rows.append(row)
        if sge.get("sge_curve"):
            sge_curves_by_date[dt_str] = sge["sge_curve"]
            latest_sge_curve = {"date": dt_str, "points": sge["sge_curve"]}
        if shfe.get("shfe_term_structure"):
            latest_shfe_curve = {"date": dt_str, "points": shfe["shfe_term_structure"]}

    end_status = market_status_for_date(end_dt)
    if not rows:
        if end_status["status"] == "market_closed" or end_dt.weekday() >= 5:
            # Market closed (or weekend): publish an explicit empty payload so
            # the update step retains the last valid data and labels the day
            # as 休市 instead of reporting a failure.
            args.output_csv.parent.mkdir(parents=True, exist_ok=True)
            csv_fields = [
                "date", "spot", "spot_contract", "shfe_iv", "sge_iv",
                "sge_1w", "sge_3m", "sge_6m", "sge_1y", "sge_1m_rr25", "sge_1m_bf25",
                "data_source", "market_note",
            ]
            with args.output_csv.open("w", newline="", encoding="utf-8") as handle:
                writer = csv.DictWriter(handle, fieldnames=csv_fields)
                writer.writeheader()
            payload = {
                "fetched_at": datetime.now(SHANGHAI_TZ).isoformat(),
                "range": {"start": start_dt.isoformat(), "end": end_dt.isoformat()},
                "duration_s": round(time.monotonic() - t0, 2),
                "shfe_days_fetched": len(shfe_by_date),
                "sge_days_fetched": len(sge_by_date),
                "warnings": warnings,
                "market_status": end_status,
                "rows": [],
                "term_structure": {
                    "sge_latest": None,
                    "sge_comparisons": {},
                    "shfe_latest": None,
                },
            }
            args.output_json.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            print(f"{end_status['note'] or 'Weekend.'} No new rows; last valid data will be retained.")
            return 0
        # A normal trading day with no data is a real update failure.
        print(
            f"No trading-day SHFE data found in {start_dt}..{end_dt}; "
            f"{end_dt} is a normal trading day, so this is reported as a failure.",
            file=sys.stderr,
        )
        return 1

    # Pick comparison SGE curves (approx 5 and 20 trading days prior) for term-structure shift view
    curve_dates = sorted(sge_curves_by_date)
    comparison_curves: dict[str, Any] = {}
    if len(curve_dates) >= 6:
        d5 = curve_dates[-6]
        comparison_curves["prev_5d"] = {"date": d5, "points": sge_curves_by_date[d5]}
    if len(curve_dates) >= 21:
        d20 = curve_dates[-21]
        comparison_curves["prev_20d"] = {"date": d20, "points": sge_curves_by_date[d20]}

    args.output_csv.parent.mkdir(parents=True, exist_ok=True)
    csv_fields = [
        "date", "spot", "spot_contract", "shfe_iv", "sge_iv",
        "sge_1w", "sge_3m", "sge_6m", "sge_1y", "sge_1m_rr25", "sge_1m_bf25",
        "data_source", "market_note",
    ]
    with args.output_csv.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=csv_fields)
        writer.writeheader()
        writer.writerows({k: row.get(k) for k in csv_fields} for row in rows)

    duration_s = round(time.monotonic() - t0, 2)
    payload = {
        "fetched_at": datetime.now(SHANGHAI_TZ).isoformat(),
        "range": {"start": start_dt.isoformat(), "end": end_dt.isoformat()},
        "duration_s": duration_s,
        "shfe_days_fetched": len(shfe_by_date),
        "sge_days_fetched": len(sge_by_date),
        "warnings": warnings,
        "market_status": end_status,
        "rows": rows,
        "term_structure": {
            "sge_latest": latest_sge_curve,
            "sge_comparisons": comparison_curves,
            "shfe_latest": latest_shfe_curve,
        },
    }
    args.output_json.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    last = rows[-1]
    print(
        f"Fetched {len(rows)} trading days ({rows[0]['date']}..{last['date']}) in {duration_s}s. "
        f"Latest: spot={last['spot']} ({last['spot_contract']}), shfe_iv={last['shfe_iv']}, sge_iv={last['sge_iv']}. "
        f"Warnings: {len(warnings)}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
