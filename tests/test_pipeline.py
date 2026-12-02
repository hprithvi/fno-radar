"""Offline tests: parsers on synthetic inputs, classifier, scorer, and an end-to-end sample build.
Run: python -m unittest discover tests"""
import json
import subprocess
import sys
import unittest
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from fetchers import html_list, nse, rss  # noqa: E402
from pipeline import classify, config, score  # noqa: E402

RSS = b"""<?xml version="1.0"?><rss><channel>
<item><title>Consultation paper on review of framework for index derivatives</title>
<link>https://www.sebi.gov.in/x.html</link><pubDate>Fri, 05 Sep 2026 10:00:00 +0530</pubDate>
<description>&lt;p&gt;Seeks comments on lot size and expiry&lt;/p&gt;</description></item>
<item><title>Results of auction of Treasury Bills</title><link>https://rbi.org.in/y</link>
<pubDate>Fri, 05 Sep 2026 10:00:00 +0530</pubDate></item>
</channel></rss>"""

HTML = """<html><body><table>
<tr><td>1</td><td><a href="/docs/ed1.pdf">Exposure Draft on IRDAI (Insurance Products) Regulations, 2026</a></td><td>12-09-2026</td></tr>
<tr><td>2</td><td>Exposure draft on reinsurance amendments dated 03/08/2026</td><td><a href="/docs/ed2.pdf">Download</a></td></tr>
<tr><td><a href="/">Home</a></td></tr></table></body></html>"""


class Parsers(unittest.TestCase):
    def test_rss(self):
        items = rss.parse_feed("sebi", RSS, {"exclude": ["auction"]})
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["date"], "2026-09-05")
        self.assertIn("lot size", items[0]["summary"])

    def test_html_list(self):
        items = html_list.parse_page("irdai", HTML, "https://irdai.gov.in/exposure-drafts", {"container": "table"})
        self.assertEqual(len(items), 2)
        self.assertEqual(items[0]["url"], "https://irdai.gov.in/docs/ed1.pdf")
        self.assertEqual(items[0]["date"], "2026-09-12")
        self.assertEqual(items[1]["date"], "2026-08-03")

    def test_nse(self):
        ban = nse.parse_ban_list("Securities in Ban For Trade Date 26-SEP-2026:\n1,IDEA\n2,IEX\n")
        self.assertEqual(ban, ["IDEA", "IEX"])
        live = nse.parse_lots("UNDERLYING,SYMBOL,SEP-26\nNIFTY 50,NIFTY,65\nInfosys,INFY,400\nNewco,NEWCO,100\n")
        self.assertEqual(live, {"INFY", "NEWCO"})
        items = nse.build_items("nse", ban, "2026-09-26")
        self.assertEqual([i["tickers"] for i in items], [["IDEA"], ["IEX"]])
        diff = nse.universe_diff(live, {"INFY", "IDEA", "IEX", "OLDCO"}, "2026-09-26")
        self.assertEqual(diff["missing_from_config"], ["NEWCO"])
        self.assertIn("OLDCO", diff["not_on_nse"])


class Suppression(unittest.TestCase):
    CFG = config.load("sources")["sources"]["nse"]

    def _hidden(self, title, summary=""):
        from pipeline import build
        return build.suppressed({"title": title, "summary": summary}, self.CFG)

    def test_stock_inclusion_exclusion_hidden(self):
        for t in ["Introduction of F&O contracts on Anand Rathi Wealth, Siemens Energy India and Ujjivan Small Finance Bank",
                  "Introduction of Futures & Options contracts on 3 securities",
                  "Exclusion of Futures & Options contracts on securities",
                  "Futures and Options contracts - exclusion of securities",
                  "Stocks exit from F&O segment",
                  "Contracts for new expiry months in the following security will not be issued"]:
            self.assertTrue(self._hidden(t), t)

    def test_index_products_and_other_notices_kept(self):
        for t in ["Introduction of F&O contracts on Nifty India FPI 150 index",
                  "F&O contracts on Nifty India FPI 150 index available for trading",
                  "Additional exposure margin of 15% on securities where top 10 clients exceed 20% of MWPL",
                  "IDEA in F&O ban period (open interest above 95% of market-wide position limit)"]:
            self.assertFalse(self._hidden(t), t)

    def test_other_sources_unaffected(self):
        from pipeline import build
        sebi = config.load("sources")["sources"]["sebi"]
        self.assertFalse(build.suppressed({"title": "Introduction of F&O contracts on XYZ", "summary": ""}, sebi))


class Classification(unittest.TestCase):
    def test_stage_and_tags(self):
        raw = {"id": "x", "source": "cerc", "title": "Draft regulations on market coupling",
               "summary": "Impact on Indian Energy Exchange", "url": "", "date": "2026-09-01"}
        item = classify.classify(raw, config.load("sources")["sources"]["cerc"])
        self.assertEqual(item["stage"], "draft")
        self.assertIn("power", item["sectors"])
        self.assertIn("IEX", item["tickers"])

    def test_no_false_bank_ban(self):
        terms = [t for t, _ in classify.impact_terms("banks raise capital")]
        self.assertNotIn("ban", terms)
        self.assertNotIn("cap", terms)

    def test_require_keyword_drops_noise(self):
        raw = {"id": "y", "source": "pib", "title": "President greets citizens on festival", "summary": "", "url": "", "date": "2026-09-01"}
        self.assertIsNone(classify.classify(raw, config.load("sources")["sources"]["pib"]))


class Scoring(unittest.TestCase):
    def test_stated_date_wins(self):
        item = {"source": "nse", "stage": "final", "date": "2026-09-12",
                "title": "Introduction of F&O contracts", "summary": "with effect from September 30, 2026"}
        h = score.horizon(item, date(2026, 9, 26))
        self.assertEqual(h["expected_date"], "2026-09-30")
        self.assertEqual(h["bucket"], "Within 1 month")

    def test_lag_override(self):
        item = {"source": "dgtr", "stage": "initiation", "date": "2024-12-19", "title": "Initiation of safeguard investigation", "summary": ""}
        h = score.horizon(item, date(2024, 12, 19))
        self.assertEqual(h["expected_date"], "2025-04-21")  # matches the real provisional duty date

    def test_score_range(self):
        item = {"source": "sebi", "stage": "consultation", "date": "2026-09-20", "sectors": ["capital_markets"],
                "tickers": [], "impact_terms": [("lot size", 0.3)], "title": "t"}
        s = score.score(item, {"authority": 0.9, "name": "SEBI"}, date(2026, 9, 26))
        self.assertTrue(0 <= s["score"] <= 100)


class Direction(unittest.TestCase):
    def _item(self, title, summary, sectors, tickers=()):
        return {"title": title, "summary": summary, "sectors": list(sectors), "tickers": list(tickers)}

    def test_margin_negative_sector_wide(self):
        from pipeline import direction
        im = direction.assess(self._item("Additional exposure margin of 15% on securities", "", ["capital_markets"]))
        self.assertEqual(im["overall"]["direction"], "negative")
        self.assertEqual(len(im["companies"]), len(config.sectors()["capital_markets"]["tickers"]))
        self.assertTrue(all(c["basis"] == "sector-wide exposure" for c in im["companies"]))

    def test_ticker_override_beats_sector(self):
        from pipeline import direction
        im = direction.assess(self._item("Brent crude stays above $100", "", ["oil_gas"]))
        by = {c["ticker"]: c["direction"] for c in im["companies"]}
        self.assertEqual(by["ONGC"], "positive")
        self.assertEqual(by["IOC"], "mixed")          # sector override
        self.assertEqual(im["overall"]["direction"], "negative")

    def test_named_ticker_only(self):
        from pipeline import direction
        im = direction.assess(self._item("Draft notification on market coupling", "", ["power"], ["IEX"]))
        self.assertEqual([c["ticker"] for c in im["companies"]], ["IEX"])
        self.assertEqual(im["companies"][0]["direction"], "negative")

    def test_fallback_neutral(self):
        from pipeline import direction
        im = direction.assess(self._item("Annual conference held", "", ["banks"]))
        self.assertEqual(im["overall"]["direction"], "neutral")
        self.assertIsNone(im["overall"]["rule"])


class EndToEnd(unittest.TestCase):
    def test_sample_build(self):
        subprocess.run([sys.executable, str(ROOT / "run_all.py"), "--sample", "--daily", "--as-of", "2026-09-26"],
                       check=True, capture_output=True)
        out = ROOT / "sample_data"            # sample runs never write to data/
        data = json.loads((out / "items.json").read_text(encoding="utf-8"))
        self.assertGreater(len(data["items"]), 20)
        self.assertEqual(len(data["sectors"]), 19)
        status = json.loads((out / "status.json").read_text(encoding="utf-8"))
        self.assertTrue(all(r["ok"] for r in status["datasets"]), status["datasets"])
        oi = json.loads((out / "latest" / "oi.json").read_text(encoding="utf-8"))
        self.assertIsNotNone(oi["IEX"]["latest"])
        for ds in ("events", "options", "status"):
            self.assertTrue(list((out / "history" / ds).glob("*.parquet")), ds)


if __name__ == "__main__":
    unittest.main()
