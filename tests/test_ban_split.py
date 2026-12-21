"""F&O ban events are kept out of Home's scored list and shown in the F&O ban section."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from pipeline.ban import is_fo_ban  # noqa: E402


def it(title, summary="", rule=None, **kw):
    d = {"title": title, "summary": summary, **kw}
    if rule:
        d["impact"] = {"overall": {"rule": rule}}
    return d


class BanSplit(unittest.TestCase):
    def test_ban_events(self):
        for t in ["BANDHANBNK in F&O ban period (open interest above 95% of market-wide position limit)",
                  "SAIL enters FnO ban as OI crosses limit",
                  "Three stocks in derivatives ban on Monday",
                  "NSE adds IEX to ban list",
                  "SEBI revises MWPL computation for single-stock derivatives",
                  "Securities in ban for trade date 22-Dec-2026"]:
            self.assertTrue(is_fo_ban(it(t)), t)

    def test_rule_tag(self):
        self.assertTrue(is_fo_ban(it("Stock X restricted", rule="fo_ban")))

    def test_not_ban(self):
        for t in ["Delhi bans outdoor civil construction from November 1, 2026",
                  "RBI bans co-lending by small NBFCs",
                  "SEBI tightens intraday position limit monitoring for index options",
                  "Banks raise capital"]:
            self.assertFalse(is_fo_ban(it(t)), t)

    def test_flag_wins(self):
        self.assertFalse(is_fo_ban(it("X in F&O ban period", fo_ban=False)))
        self.assertTrue(is_fo_ban(it("anything", fo_ban=True)))


if __name__ == "__main__":
    unittest.main()
