#!/usr/bin/env python3
"""Market-closure handling: closed days retain last valid data, no-afternoon-
auction days are marked, and normal trading-day failures still fail."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import update  # noqa: E402
from market_calendar import market_status_for_date  # noqa: E402

HISTORY_CSV = (
    "date,spot,spot_contract,shfe_iv,sge_iv,data_source\n"
    "2026-12-23,800.0,au2612,25.0,24.5,SHFE+SGE Official\n"
    "2026-12-24,801.0,au2612,25.1,24.6,SHFE+SGE Official\n"
)


class MarketCalendarTest(unittest.TestCase):
    def test_closed_dates(self) -> None:
        for day in ("2026-12-25", "2026-12-28", "2027-01-01"):
            status = market_status_for_date(day)
            self.assertEqual(status["status"], "market_closed", day)
            self.assertTrue(status["retain_last_valid_data"], day)

    def test_no_afternoon_auction_dates(self) -> None:
        for day in ("2026-12-24", "2026-12-31"):
            status = market_status_for_date(day)
            self.assertEqual(status["status"], "no_afternoon_auction", day)
            self.assertIn("无下午拍卖", status["note"], day)

    def test_normal_trading_day(self) -> None:
        self.assertEqual(market_status_for_date("2026-12-29")["status"], "trading_day")


class UpdateMarketClosureTest(unittest.TestCase):
    def run_update(self, payload: dict) -> tuple[int, dict, list]:
        tmp = Path(tempfile.mkdtemp())
        data_dir = tmp / "data"
        data_dir.mkdir()
        (data_dir / "gold_iv_history.csv").write_text(HISTORY_CSV, encoding="utf-8")
        incoming = tmp / "incoming.json"
        incoming.write_text(json.dumps(payload), encoding="utf-8")
        with (
            mock.patch.object(update, "DATA_DIR", data_dir),
            mock.patch.object(update, "HISTORY_PATH", data_dir / "gold_iv_history.csv"),
            mock.patch.object(update, "LATEST_PATH", data_dir / "latest.json"),
            mock.patch.object(update, "RUN_HISTORY_PATH", data_dir / "run_history.json"),
            mock.patch.object(sys, "argv", ["update.py", "--input", str(incoming)]),
        ):
            code = update.main()
        latest = (
            json.loads((data_dir / "latest.json").read_text(encoding="utf-8"))
            if (data_dir / "latest.json").exists()
            else {}
        )
        runs = json.loads((data_dir / "run_history.json").read_text(encoding="utf-8"))
        return code, latest, runs

    def test_closed_day_retains_last_valid_data(self) -> None:
        code, latest, runs = self.run_update(
            {"range": {"start": "2026-12-30", "end": "2027-01-01"}, "warnings": [], "rows": []}
        )
        self.assertEqual(code, 0)
        self.assertEqual(latest["market_status"]["status"], "market_closed")
        self.assertEqual(latest["market_status"]["last_valid_date"], "2026-12-24")
        self.assertEqual(latest["latest"]["date"], "2026-12-24")
        self.assertNotIn("2027-01-01", [r["date"] for r in latest["rows"]])
        self.assertEqual(runs[0]["status"], "market_closed")

    def test_no_afternoon_auction_day_is_marked(self) -> None:
        code, latest, runs = self.run_update(
            {
                "range": {"start": "2026-12-31", "end": "2026-12-31"},
                "warnings": [],
                "rows": [
                    {
                        "date": "2026-12-31",
                        "spot": 802.0,
                        "spot_contract": "au2612",
                        "shfe_iv": 25.2,
                        "sge_iv": 24.7,
                        "data_source": "SHFE+SGE Official",
                    }
                ],
            }
        )
        self.assertEqual(code, 0)
        self.assertEqual(latest["market_status"]["status"], "no_afternoon_auction")
        self.assertIn("无下午拍卖", latest["latest"]["market_note"])
        self.assertEqual(runs[0]["status"], "success")

    def test_normal_trading_day_without_data_still_fails(self) -> None:
        code, _latest, runs = self.run_update(
            {"range": {"start": "2026-12-29", "end": "2026-12-29"}, "warnings": [], "rows": []}
        )
        self.assertEqual(code, 1)
        self.assertEqual(runs[0]["status"], "failed")


if __name__ == "__main__":
    unittest.main()
