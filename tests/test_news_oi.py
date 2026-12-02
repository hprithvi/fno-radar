"""Offline tests for news ranking/summarising and OI parsing."""
import csv
import io
import sys
import unittest
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from news import extract, rank, search, summarize  # noqa: E402
from oi import parse, service  # noqa: E402

GNEWS = b"""<?xml version="1.0"?><rss><channel>
<item><title>CERC notifies market coupling; IEX shares slump - Mint</title><link>https://news.google.com/rss/articles/abc</link>
<pubDate>Mon, 21 Sep 2026 09:00:00 GMT</pubDate><source url="https://www.livemint.com">Mint</source></item>
<item><title>Market coupling: what it means for power exchanges - The Economic Times</title><link>https://news.google.com/rss/articles/def</link>
<pubDate>Sun, 20 Sep 2026 09:00:00 GMT</pubDate><source url="https://economictimes.indiatimes.com">The Economic Times</source></item>
<item><title>Celebrity wedding photos - Gossip Daily</title><link>https://news.google.com/rss/articles/zzz</link>
<pubDate>Sun, 20 Sep 2026 09:00:00 GMT</pubDate><source url="https://gossipdaily.example">Gossip Daily</source></item>
<item><title>Monsoon covers the country - BusinessLine</title><link>https://news.google.com/rss/articles/ghi</link>
<pubDate>Sun, 20 Sep 2026 09:00:00 GMT</pubDate><source url="https://www.thehindubusinessline.com">BusinessLine</source></item>
</channel></rss>"""

ITEM = {"id": "t1", "title": "Draft notification on market coupling framework for power exchanges",
        "summary": "Grid-India as Market Coupling Operator. Material for Indian Energy Exchange.",
        "tickers": ["IEX"], "impact_terms": ["market coupling"]}


class News(unittest.TestCase):
    def test_whitelist_and_rank(self):
        cands = search._parse_rss(GNEWS, google=True)
        self.assertEqual({c["publisher"] for c in cands}, {"Mint", "The Economic Times", "BusinessLine"})
        self.assertEqual(cands[0]["title"], "CERC notifies market coupling; IEX shares slump")
        terms = search.issue_terms(ITEM)
        self.assertIn('"Indian Energy Exchange"', search.google_query(terms))
        top = rank.pick(cands, terms, date(2026, 9, 26))
        self.assertEqual(len(top), 2)          # monsoon story is irrelevant
        self.assertNotIn("Monsoon", " ".join(t["title"] for t in top))

    def test_extract_and_summarize(self):
        html = "<html><body><nav>Menu</nav><article>" + "".join(
            f"<p>{t}</p>" for t in [
                "The power regulator has notified the market coupling framework, making Grid-India the coupling operator for all exchanges.",
                "Analysts said market coupling would erode the price discovery advantage of Indian Energy Exchange over rival platforms.",
                "Shares of IEX fell sharply after the notification as investors priced in lower market share over time.",
                "Also read: Top stocks to watch today on Dalal Street and beyond the obvious picks for the week."]) + "</article></body></html>"
        text = extract.body_text(html)
        self.assertNotIn("Also read", text)
        docs = [{"ref": 1, "text": text}, {"ref": 2, "text": "Market coupling will create a uniform clearing price across power exchanges, the regulator said on Monday."}]
        out = summarize.summarize(docs, search.issue_terms(ITEM)["all"], n=3, per_doc=2)
        self.assertTrue(1 <= len(out) <= 3)
        self.assertTrue(all(o["ref"] in (1, 2) for o in out))
        self.assertLessEqual(sum(1 for o in out if o["ref"] == 1), 2)


def udiff_rows():
    head = "TradDt,FinInstrmTp,TckrSymb,XpryDt,StrkPric,OptnTp,ClsPric,SttlmPric,PrvsClsgPric,UndrlygPric,OpnIntrst,ChngInOpnIntrst,TtlTradgVol"
    body = """2026-09-25,STF,IEX,2026-09-29,,,150.5,150.5,148.0,150.2,1000000,50000,900
2026-09-25,STF,IEX,2026-10-27,,,151.4,151.4,149.0,150.2,200000,10000,100
2026-09-25,STO,IEX,2026-09-29,160,CE,2.1,2.1,2.5,150.2,500000,0,50
2026-09-25,STO,IEX,2026-09-29,170,CE,0.8,0.8,1.0,150.2,700000,0,50
2026-09-25,STO,IEX,2026-09-29,140,PE,1.9,1.9,1.5,150.2,600000,0,50
2026-09-25,STO,IEX,2026-10-27,130,PE,1.0,1.0,1.0,150.2,900000,0,50
2026-09-25,STF,ZZZ,2026-09-29,,,10,10,10,10,5,0,1"""
    return list(csv.DictReader(io.StringIO(head + "\n" + body)))


class OI(unittest.TestCase):
    def test_parse_udiff(self):
        agg = parse.aggregate(udiff_rows(), only={"IEX"})
        m = agg["IEX"]
        self.assertNotIn("ZZZ", agg)
        self.assertEqual(m["fut_oi"], 1_200_000)
        self.assertEqual(m["fut_price"], 150.5)          # near-month
        self.assertEqual(m["call_oi"], 1_200_000)
        self.assertEqual(m["put_oi"], 1_500_000)
        self.assertEqual(m["pcr"], 1.25)
        self.assertEqual(m["call_wall"], 170.0)           # near expiry only
        self.assertEqual(m["put_wall"], 140.0)

    def test_parse_mcx_style_keys(self):
        rows = [{"Symbol": "GOLD", "InstrumentName": "FUTCOM", "ExpiryDate": "05DEC2026", "StrikePrice": "0",
                 "OptionType": "-", "Close": "76500", "OpenInterest": "15000", "PreviousClose": "76000"},
                {"Symbol": "GOLD", "InstrumentName": "OPTFUT", "ExpiryDate": "25NOV2026", "StrikePrice": "78000",
                 "OptionType": "CE", "Close": "400", "OpenInterest": "3000", "PreviousClose": "380"}]
        m = parse.aggregate(rows, only={"GOLD"})["GOLD"]
        self.assertEqual((m["fut_oi"], m["fut_price"], m["call_oi"]), (15000, 76500, 3000))

    def test_parse_mcx_website_csv(self):
        """The CSV downloaded by hand from mcxindia.com (dropped into data/oi/mcx/inbox/) parses too."""
        text = ("\ufeffDate,Instrument Name,Symbol,Expiry Date,Option Type,Strike Price,Open,High,Low,Close,"
                "Previous Close,Volume(Lots),Volume(In 000s),Value(Lacs),Open Interest(Lots)\n"
                "02 Dec 2026,FUTCOM,GOLD,05FEB2027,-,0,76000,76900,75800,76500,76000,9000,9,6800,15000\n"
                "02 Dec 2026,OPTFUT,GOLD,26JAN2027,CE,78000,390,410,380,400,380,500,0,20,3000\n"
                "02 Dec 2026,OPTFUT,GOLD,26JAN2027,PE,74000,300,310,290,305,320,400,0,12,2400\n")
        rows = list(csv.DictReader(io.StringIO(text)))
        m = parse.aggregate(rows, only={"GOLD"})["GOLD"]
        self.assertEqual((m["fut_oi"], m["fut_price"], m["call_oi"], m["put_oi"], m["fut_volume"]),
                         (15000, 76500, 3000, 2400, 9000))

    def test_buildup_and_summary(self):
        self.assertEqual(parse.buildup(2, 100)["label"], "Long buildup")
        self.assertEqual(parse.buildup(-2, 100)["label"], "Short buildup")
        self.assertEqual(parse.buildup(2, -100)["label"], "Short covering")
        self.assertEqual(parse.buildup(-2, -100)["label"], "Long unwinding")
        snaps = [{"date": "2026-09-24", "symbols": {"IEX": {"fut_oi": 1_000_000, "fut_price": 148.0}}},
                 {"date": "2026-09-25", "symbols": {"IEX": parse.aggregate(udiff_rows(), {"IEX"})["IEX"]}}]
        out = service.summarise("IEX", snaps, "nse")
        self.assertEqual(out["latest"]["buildup"]["label"], "Long buildup")
        self.assertEqual(out["latest"]["oi_chg"], 200_000)
        self.assertEqual(len(out["history"]), 2)

    def test_synthetic_flagged(self):
        o = service.get_oi("GOLD", sample=True, today=date(2026, 9, 26))
        self.assertTrue(o["synthetic"])
        self.assertEqual(o["exchange"], "MCX")
        self.assertEqual(len(o["history"]), 20)


if __name__ == "__main__":
    unittest.main()
