"""Offline tests for option chains, Black-76 IV, expiry selection and the ATM window."""
import csv
import math
import sys
import unittest
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from oi import options  # noqa: E402

FIXTURE = ROOT / "fixtures" / "sample_bhavcopy.csv"


class IV(unittest.TestCase):
    def test_round_trip(self):
        for kind in ("C", "P"):
            for K in (90, 100, 115):
                price = options.bs_price(100, K, 0.25, 0.065, 0.3, kind)
                self.assertAlmostEqual(options.implied_vol(price, 100, K, 0.25, 0.065, kind), 0.3, places=4)

    def test_known_value(self):
        # Black-76 ATM call: F=K=100, T=1, r=0, sigma=0.2 -> 100 * (2N(0.1) - 1) = 7.9656
        self.assertAlmostEqual(options.bs_price(100, 100, 1.0, 0.0, 0.2, "C"), 7.9656, places=3)

    def test_put_call_parity(self):
        F, K, T, r, s = 105, 100, 0.5, 0.06, 0.25
        c, p = options.bs_price(F, K, T, r, s, "C"), options.bs_price(F, K, T, r, s, "P")
        self.assertAlmostEqual(c - p, math.exp(-r * T) * (F - K), places=6)

    def test_no_solution(self):
        self.assertIsNone(options.implied_vol(1.0, 120, 100, 0.1, 0.065, "C"))   # below intrinsic
        self.assertIsNone(options.implied_vol(0, 100, 100, 0.1, 0.065, "C"))
        self.assertIsNone(options.implied_vol(5, 100, 100, 0, 0.065, "C"))        # expired


class DetailDates(unittest.TestCase):
    def test_latest_dmy(self):
        from fetchers.html_list import latest_dmy
        text = "29/09/2025 initiation  01/12/2026 final findings  31/02/2026 bad  15/01/2027 future"
        self.assertEqual(latest_dmy(text, today=date(2026, 12, 2)), "2026-12-01")
        self.assertIsNone(latest_dmy("no dates here"))


class Expiries(unittest.TestCase):
    def test_monthly_skips_weeklies(self):
        exps = ["2026-12-01", "2026-12-08", "2026-12-15", "2026-12-29", "2027-01-05", "2027-01-25", "2027-02-23"]
        self.assertEqual(options.monthly_expiries(exps, date(2026, 12, 2)), ["2026-12-29", "2027-01-25"])

    def test_on_expiry_day(self):
        self.assertEqual(options.monthly_expiries(["2026-12-29", "2027-01-25"], date(2026, 12, 29)),
                         ["2026-12-29", "2027-01-25"])
        self.assertEqual(options.monthly_expiries(["2026-12-29", "2027-01-25"], date(2026, 12, 30)), ["2027-01-25"])


class Window(unittest.TestCase):
    def test_five_each_side(self):
        strikes = [{"strike": float(k)} for k in range(1200, 1500, 10)]
        win, atm = options.atm_window(strikes, 1349.1)
        # 5 strikes at or below 1349.1 and 5 above it
        self.assertEqual([s["strike"] for s in win], [1300, 1310, 1320, 1330, 1340, 1350, 1360, 1370, 1380, 1390])
        self.assertEqual(atm, 1350.0)

    def test_edge_of_chain(self):
        win, atm = options.atm_window([{"strike": 100.0}, {"strike": 110.0}], 104)
        self.assertEqual(len(win), 2)
        self.assertEqual(atm, 100.0)
        self.assertEqual(options.atm_window([], 100), ([], None))


class Chains(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with FIXTURE.open(newline="", encoding="utf-8") as fh:
            cls.rows = list(csv.DictReader(fh))
        cls.day = date.fromisoformat(cls.rows[0]["TradDt"])

    def test_fixture_chain(self):
        ch = options.chains(self.rows, self.day, 0.065, {"RELIANCE", "NIFTY"})
        self.assertEqual(set(ch), {"RELIANCE", "NIFTY"})
        for sym, kinds in ch.items():
            self.assertEqual(set(kinds), {"current", "next"})
            for c in kinds.values():
                win, atm = options.atm_window(c["strikes"], c["underlying"])
                self.assertEqual(len(win), 10)
                row = next(s for s in win if s["strike"] == atm)
                self.assertGreater(c["forward"], c["underlying"] * 0.95)
                for side in "CP":
                    self.assertTrue(0.05 < row[side]["iv"] < 1.0, (sym, side, row[side]["iv"]))

    def test_settlement_used_when_untraded(self):
        ch = options.chains(self.rows, self.day, 0.065, {"RELIANCE"})["RELIANCE"]
        legs = [s[x] for c in ch.values() for s in c["strikes"] for x in "CP" if x in s]
        self.assertTrue(all(l["price_basis"] == "settlement" for l in legs if not l["volume"]))
        self.assertTrue(all(l["price_basis"] == "close" for l in legs if l["volume"]))

    def test_flatten(self):
        ch = options.chains(self.rows, self.day, 0.065, {"RELIANCE"})
        flat = options.flatten(self.day, ch)
        self.assertTrue(flat)
        self.assertEqual({r["expiry_kind"] for r in flat}, {"current", "next"})
        self.assertTrue({"date", "symbol", "expiry", "strike", "type", "price", "iv", "oi"} <= set(flat[0]))


if __name__ == "__main__":
    unittest.main()
