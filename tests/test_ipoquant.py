import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import ipoquant.cache as cache_mod
from ipoquant.analytics import analyze_tradebook_rows, compute_indicators
from ipoquant.config import STRIPPED_KITE_ENV_VARS, clean_kite_env
from ipoquant.formatting import fmt_inr, normalize_symbol
from ipoquant.intraday import calculate_mis_net, calculate_position_size, compute_pivots
from ipoquant.ipo import _score_ipo
from ipoquant.journal import _entry_pnl
from ipoquant.kite_free import _sparkline
from ipoquant.portfolio import calculate_delivery_net
from ipoquant.stream import tick_direction
from ipoquant.telegram_bot import handle_bot_command
from ipoquant.trade import build_alert_create_cmd, build_modify_cmd, build_order_cmd, check_preflight


class TestIPOQuantMath(unittest.TestCase):
    def test_fmt_inr_and_normalize(self):
        self.assertEqual(fmt_inr(14875), "\u20b914,875.00")
        self.assertEqual(fmt_inr(-250, signed=True), "-\u20b9250.00")
        self.assertEqual(fmt_inr(250, signed=True), "+\u20b9250.00")
        self.assertEqual(normalize_symbol("carlindia"), "NSE:CARLINDIA")
        self.assertEqual(normalize_symbol("bse:tcs"), "BSE:TCS")

    def test_delivery_charges_and_tax(self):
        stcg = calculate_delivery_net(425.0, 503.8, 35, "stcg")
        self.assertAlmostEqual(stcg["gross_pnl"], 2758.0, places=2)
        self.assertEqual(stcg["stt"], 33.0)
        self.assertEqual(stcg["dp_charge"], 15.34)
        self.assertGreater(stcg["est_tax"], 0)
        self.assertAlmostEqual(stcg["take_home"], stcg["net_before_tax"] - stcg["est_tax"], places=2)

        ltcg = calculate_delivery_net(425.0, 550.0, 35, "ltcg")
        self.assertEqual(ltcg["est_tax"], 0.0)  # under Rs 1.25L annual exemption

    def test_ipo_scoring_bounds(self):
        high_score, _, _ = _score_ipo({
            "type": "Mainboard", "est_listing_gain_pct": 30.0,
            "gmp_sources": 6, "gmp_median": 50.0, "gmp_min": 48.0, "gmp_max": 52.0,
        })
        low_score, _, _ = _score_ipo({
            "type": "SME", "est_listing_gain_pct": -5.0,
            "gmp_sources": 1, "gmp_median": 0.0, "gmp_min": 0.0, "gmp_max": 0.0,
        })
        self.assertGreater(high_score, low_score)
        self.assertTrue(0 <= high_score <= 100)
        self.assertTrue(0 <= low_score <= 100)

    def test_journal_entry_pnl(self):
        self.assertIsNone(_entry_pnl({"status": "applied", "lots": 1, "lot_size": 35, "price": 425, "exit_price": None}))
        self.assertAlmostEqual(
            _entry_pnl({"status": "sold", "lots": 1, "lot_size": 35, "price": 425, "exit_price": 503.8}),
            2758.0,
            places=2,
        )

    def test_sparkline(self):
        self.assertEqual(_sparkline([]), "")
        self.assertEqual(len(_sparkline([10, 20, 15, 30])), 4)

    def test_clean_kite_env_strips_keys(self):
        import os
        old = {k: os.environ.get(k) for k in STRIPPED_KITE_ENV_VARS}
        try:
            for k in STRIPPED_KITE_ENV_VARS:
                os.environ[k] = "dummy"
            cleaned = clean_kite_env()
            for k in STRIPPED_KITE_ENV_VARS:
                self.assertNotIn(k, cleaned)
        finally:
            for k, v in old.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v

    def test_cache_hit(self):
        with tempfile.TemporaryDirectory() as tmp:
            orig_dir = cache_mod.CACHE_DIR
            try:
                cache_mod.CACHE_DIR = Path(tmp)
                (Path(tmp) / "sample.json").write_text(json.dumps({"ok": True}), encoding="utf-8")
                data, src = cache_mod.fetch_json_cached("https://invalid.local/none", "sample", ttl=600)
                self.assertEqual(data, {"ok": True})
                self.assertIn("cache", src)
            finally:
                cache_mod.CACHE_DIR = orig_dir

    def test_compute_indicators(self):
        candles = [
            [f"2026-11-{i:02d}T00:00:00+0530", 100 + i, 102 + i, 99 + i, 101 + i, 1000 * i]
            for i in range(1, 32)
        ]
        ind = compute_indicators(candles, is_intraday=True)
        self.assertEqual(ind["bars"], 31)
        self.assertIsNotNone(ind["sma20"])
        self.assertIsNotNone(ind["rsi14"])
        self.assertGreater(ind["rsi14"], 70.0)  # strictly rising series
        self.assertIsNotNone(ind["macd"])
        self.assertIsNotNone(ind["bb_mid"])
        self.assertIsNotNone(ind["atr14"])
        self.assertIsNotNone(ind["vwap"])

    def test_analyze_tradebook_fifo_stcg_ltcg(self):
        rows = [
            {"symbol": "INFY", "trade_type": "buy", "quantity": "10", "price": "1000", "trade_date": "2024-01-01"},
            {"symbol": "INFY", "trade_type": "sell", "quantity": "10", "price": "1500", "trade_date": "2026-06-01"},
            {"symbol": "CARLINDIA", "trade_type": "buy", "quantity": "35", "price": "425", "trade_date": "2026-12-24"},
            {"symbol": "CARLINDIA", "trade_type": "sell", "quantity": "35", "price": "503.8", "trade_date": "2026-12-25"},
        ]
        res = analyze_tradebook_rows(rows)
        self.assertEqual(res["matched_lots"], 2)
        self.assertAlmostEqual(res["ltcg_pnl"], 5000.0, places=2)
        self.assertAlmostEqual(res["stcg_pnl"], 2758.0, places=2)
        self.assertAlmostEqual(res["realized_pnl"], 7758.0, places=2)
        self.assertEqual(res["win_rate"], 100.0)

    def test_build_order_cmd_safety(self):
        dry_limit = build_order_cmd("BUY", "NSE", "CARLINDIA", 2, 500.0, "CNC")
        self.assertIn("--dry-run", dry_limit)
        self.assertNotIn("--confirm", dry_limit)
        self.assertIn("--price", dry_limit)
        self.assertNotIn("--market-protection", dry_limit)

        live_mkt = build_order_cmd("SELL", "NSE", "CARLINDIA", 1, None, "CNC", confirm=True)
        self.assertIn("--confirm", live_mkt)
        self.assertNotIn("--dry-run", live_mkt)
        self.assertIn("--market-protection", live_mkt)

        dry_mod = build_modify_cmd("240001", price=510.0, qty=5)
        self.assertIn("--dry-run", dry_mod)
        self.assertNotIn("--confirm", dry_mod)
        self.assertIn("--price", dry_mod)
        self.assertIn("--quantity", dry_mod)

    def test_build_alert_create_cmd_safety(self):
        dry = build_alert_create_cmd("Target", "NSE:CARLINDIA", ">=", 520.0)
        self.assertIn("--dry-run", dry)
        self.assertNotIn("--confirm", dry)
        live = build_alert_create_cmd("Target", "NSE:CARLINDIA", ">=", 520.0, confirm=True)
        self.assertIn("--confirm", live)
        self.assertNotIn("--dry-run", live)

    def test_telegram_bot_commands(self):
        from unittest.mock import MagicMock
        sess = MagicMock(is_authenticated=True)
        sess.kite.holdings.return_value = [
            {"tradingsymbol": "CARLINDIA", "quantity": 35, "t1_quantity": 0, "average_price": 425.0, "last_price": 503.8, "pnl": 2758.0}
        ]
        sess.kite.margins.return_value = {"available": {"cash": 0.0, "collateral": 0.0, "live_balance": 0.0}, "net": 0.0}

        help_txt = handle_bot_command(sess, "/help")
        self.assertIn("READ-ONLY", help_txt)
        h_txt = handle_bot_command(sess, "/holdings")
        self.assertIn("CARLINDIA", h_txt)
        self.assertIn("+₹2,758.00", h_txt)
        calc_txt = handle_bot_command(sess, "/calc 265 56 1 14")
        self.assertIn("14,840.00", calc_txt)
        self.assertIn("784.00", calc_txt)
        allot_txt = handle_bot_command(sess, "/allot 10 2 15000")
        self.assertIn("19.00%", allot_txt)
        risk_txt = handle_bot_command(sess, "/risk 50000 1 1500 1485 1530")
        self.assertIn("Qty: 33", risk_txt)
        self.assertIn("1:2.00", risk_txt)
        self.assertIsNone(handle_bot_command(sess, "plain chat message"))

    def test_intraday_pivots_mis_and_position_sizing(self):
        piv = compute_pivots(520.0, 480.0, 500.0)
        self.assertAlmostEqual(piv["p"], 500.0, places=2)
        self.assertAlmostEqual(piv["r1"], 520.0, places=2)
        self.assertAlmostEqual(piv["s1"], 480.0, places=2)
        self.assertAlmostEqual(piv["range_pct"], 8.0, places=2)

        mis = calculate_mis_net(1500.0, 1530.0, 20)
        self.assertAlmostEqual(mis["gross_pnl"], 600.0, places=2)
        self.assertGreater(mis["brokerage"], 0.0)
        self.assertLess(mis["total_charges"], 60.0)
        self.assertAlmostEqual(mis["net_pnl"], mis["gross_pnl"] - mis["total_charges"], places=2)

        sz = calculate_position_size(50000.0, 1.0, 1500.0, 1485.0, 1530.0)
        self.assertEqual(sz["direction"], "LONG")
        self.assertEqual(sz["qty"], 33)
        self.assertAlmostEqual(sz["rr_ratio"], 2.0, places=2)
        self.assertIsNotNone(sz["mis_net_target"])

    def test_tick_direction(self):
        self.assertIn("▲", tick_direction(500.0, 505.0))
        self.assertIn("▼", tick_direction(505.0, 500.0))
        self.assertIn("•", tick_direction(500.0, 500.0))
        self.assertIn("•", tick_direction(None, 500.0))

    def test_preflight_blocks_unowned_sell_and_low_cash_buy(self):
        from unittest.mock import MagicMock
        sess = MagicMock(is_authenticated=True)
        sess.kite.holdings.return_value = [{"tradingsymbol": "CARLINDIA", "quantity": 35, "t1_quantity": 0}]
        sess.kite.orders.return_value = [
            {"tradingsymbol": "CARLINDIA", "transaction_type": "SELL", "product": "CNC", "status": "OPEN", "quantity": 30, "filled_quantity": 0}
        ]
        sess.kite.margins.return_value = {"available": {"cash": 100.0}, "net": 100.0}

        ok_jpl, warns_jpl = check_preflight(sess, "SELL", "JPL", 1, "CNC")
        self.assertFalse(ok_jpl)
        self.assertTrue(any("0 share" in w for w in warns_jpl))

        ok_dup, warns_dup = check_preflight(sess, "SELL", "CARLINDIA", 10, "CNC")
        self.assertFalse(ok_dup)
        self.assertTrue(any("open sell" in w for w in warns_dup))

        ok_carl, _ = check_preflight(sess, "SELL", "CARLINDIA", 5, "CNC")
        self.assertTrue(ok_carl)

        ok_buy, warns_buy = check_preflight(sess, "BUY", "CARLINDIA", 1, "CNC", est_cost=500.0)
        self.assertFalse(ok_buy)
        self.assertTrue(any("Low balance" in w for w in warns_buy))


if __name__ == "__main__":
    unittest.main()
