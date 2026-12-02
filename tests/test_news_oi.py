"""Offline tests for news ranking/summarising, OI parsing, and the local server in sample mode."""
import csv
import io
import json
import socket
import subprocess
import sys
import time
import unittest
import urllib.request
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


class Server(unittest.TestCase):
    def test_sample_server(self):
        subprocess.run([sys.executable, str(ROOT / "run_all.py"), "--sample", "--as-of", "2026-09-26"], check=True, capture_output=True)
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        proc = subprocess.Popen([sys.executable, str(ROOT / "serve.py"), "--sample", "--no-open", "--port", str(port)],
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            base = f"http://127.0.0.1:{port}"
            for _ in range(40):
                try:
                    health = json.load(urllib.request.urlopen(base + "/api/health"))
                    break
                except OSError:
                    time.sleep(0.1)
            self.assertTrue(health["sample"])
            oi = json.load(urllib.request.urlopen(base + "/api/oi?symbol=IEX"))
            self.assertEqual(oi["name"], "Indian Energy Exchange")
            self.assertIsNotNone(oi["latest"])
            item_id = json.loads((ROOT / "data" / "items.json").read_text())["items"][0]["id"]
            news = json.load(urllib.request.urlopen(f"{base}/api/news?id={item_id}"))
            self.assertTrue(news["sample"])
            page = urllib.request.urlopen(base + "/").read()
            self.assertIn(b"F&amp;O Regulatory Radar", page)
            with self.assertRaises(urllib.error.HTTPError):
                urllib.request.urlopen(base + "/../config/sources.yaml")
        finally:
            proc.terminate()
            proc.wait()


if __name__ == "__main__":
    unittest.main()
