"""Offline tests for MWPL parsing and the approaching-ban watchlist."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from oi import mwpl  # noqa: E402

CFG = {"watch_level": 0.80, "alert_level": 0.60, "rising_days": 3, "project_sessions": 3}


def hist(sym, us, banned_last=0):
    n = len(us)
    return [{"date": f"2026-11-{10 + i:02d}", "symbol": sym, "u": u, "no_fresh": i >= n - banned_last}
            for i, u in enumerate(us)]


class Parse(unittest.TestCase):
    def test_new_format_uses_futeq(self):
        rows = mwpl.parse((ROOT / "fixtures" / "combineoi_new.csv").read_text())
        r = next(x for x in rows if x["symbol"] == "APLAPOLLO")
        self.assertAlmostEqual(r["u"], r["futeq_oi"] / r["mwpl"], places=4)
        self.assertTrue(r["no_fresh"])
        self.assertEqual(r["date"], "2026-11-27")
        self.assertFalse(next(x for x in rows if x["symbol"] == "ABB")["no_fresh"])

    def test_old_format_uses_oi(self):
        rows = mwpl.parse((ROOT / "fixtures" / "combineoi_old.csv").read_text())
        r = rows[0]
        self.assertIsNone(r["futeq_oi"])
        self.assertAlmostEqual(r["u"], r["oi"] / r["mwpl"], places=4)

    def test_two_digit_year(self):
        text = ("Date, ISIN, Scrip Name, NSE Symbol, MWPL, Open Interest, Limit for Next Day\n"
                "11-Jan-17,INE055A01016,CENTURY TEXTILES LTD,CENTURYTEX,11671128,12071400,No Fresh Positions\n")
        self.assertEqual(mwpl.parse(text)[0]["date"], "2017-01-11")

    def test_bad_header(self):
        with self.assertRaises(ValueError):
            mwpl.parse("a,b,c\n1,2,3\n")


class Watchlist(unittest.TestCase):
    def test_projection(self):
        self.assertAlmostEqual(mwpl.sessions_to(0.95, [0.70, 0.75, 0.80, 0.85]), 2.0)
        self.assertIsNone(mwpl.sessions_to(0.95, [0.85, 0.80, 0.75]))      # falling
        self.assertEqual(mwpl.sessions_to(0.95, [0.90, 0.97]), 0.0)

    def test_rules(self):
        h = {
            "HIGH": hist("HIGH", [0.70, 0.75, 0.78, 0.82]),          # >= 80%: listed
            "FAST": hist("FAST", [0.55, 0.63, 0.71, 0.79]),          # 79%, rising 8pp/day: ~2 sessions to 95%
            "SLOW": hist("SLOW", [0.60, 0.61, 0.62, 0.63]),          # rising but far from 95%: not listed
            "FLAT": hist("FLAT", [0.79, 0.79, 0.79, 0.79]),          # below 80% and not rising: not listed
            "BAN": hist("BAN", [0.90, 0.96, 0.92, 0.88], banned_last=3),
        }
        wl = mwpl.watchlist(h, CFG)
        self.assertEqual([r["symbol"] for r in wl["watch"]], ["HIGH", "FAST"])
        self.assertEqual(wl["banned"][0]["symbol"], "BAN")
        self.assertEqual(wl["banned"][0]["days_in_ban"], 3)
        self.assertAlmostEqual(wl["banned"][0]["to_exit"], 0.08)
        fast = next(r for r in wl["watch"] if r["symbol"] == "FAST")
        self.assertTrue(fast["rising"])
        self.assertLessEqual(fast["sessions_to_ban"], 3)

    def test_stale_symbol_ignored(self):
        h = {"OLD": hist("OLD", [0.9])[:1], "NEW": hist("NEW", [0.5, 0.85])}
        h["OLD"][0]["date"] = "2026-11-01"
        self.assertEqual([r["symbol"] for r in mwpl.watchlist(h, CFG)["watch"]], ["NEW"])


if __name__ == "__main__":
    unittest.main()
