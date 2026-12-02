"""Offline tests for the Parquet history store and the status merge."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from history import store  # noqa: E402
from pipeline import daily  # noqa: E402


class History(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self._old = os.environ.get("FNO_DATA_DIR")
        os.environ["FNO_DATA_DIR"] = self.tmp.name

    def tearDown(self):
        if self._old is None:
            os.environ.pop("FNO_DATA_DIR", None)
        else:
            os.environ["FNO_DATA_DIR"] = self._old
        self.tmp.cleanup()

    def test_round_trip_and_range(self):
        store.write("oi", "2026-12-01", [{"date": "2026-12-01", "symbol": "IEX", "fut_oi": 100.0}])
        store.write("oi", "2026-12-02", [{"date": "2026-12-02", "symbol": "IEX", "fut_oi": 120.0},
                                          {"date": "2026-12-02", "symbol": "SBIN", "fut_oi": 5.0}])
        self.assertTrue((Path(self.tmp.name) / "history" / "oi" / "2026-12-02.parquet").exists())
        self.assertEqual(store.dates("oi"), ["2026-12-01", "2026-12-02"])
        self.assertEqual(len(store.load("oi")), 3)
        self.assertEqual(len(store.load("oi", start="2026-12-02")), 2)
        day, df = store.latest("oi")
        self.assertEqual(day, "2026-12-02")
        self.assertEqual(sorted(df["symbol"]), ["IEX", "SBIN"])

    def test_rewrite_replaces_day_and_empty_is_skipped(self):
        store.write("news", "2026-12-02", [{"ticker": "A"}, {"ticker": "B"}])
        store.write("news", "2026-12-02", [{"ticker": "C"}])
        self.assertEqual(list(store.load("news")["ticker"]), ["C"])
        self.assertIsNone(store.write("news", "2026-12-03", []))
        self.assertEqual(store.dates("news"), ["2026-12-02"])

    def test_unknown_dataset(self):
        with self.assertRaises(ValueError):
            store.write("bogus", "2026-12-02", [{"a": 1}])

    def test_keep_previous_events_when_all_sources_fail(self):
        import logging
        import run_all
        (Path(self.tmp.name) / "items.json").write_text(json.dumps(
            {"as_of": "2026-12-01", "items": [{"id": "a", "score": 80}], "sources_status": []}))
        failed = {"as_of": "2026-12-02", "generated_at": "2026-12-02T19:30:00", "items": [],
                  "sources_status": [{"id": "rbi", "ok": False}]}
        out = run_all.keep_previous_events(failed, logging.getLogger("t"))
        self.assertEqual(out["items"], [{"id": "a", "score": 80}])           # last good events kept
        self.assertEqual(out["sources_status"], failed["sources_status"])    # but today's failures are shown
        self.assertEqual(out["events_from"], "2026-12-01")

    def test_status_merge(self):
        live = Path(self.tmp.name) / "live.json"
        live.write_text(json.dumps({"results": [
            {"dataset": "Option prices", "ok": False, "message": "live failed"},
            {"dataset": "News (article text)", "ok": False, "message": "no text"}]}))
        pipeline = [{"dataset": "Option prices", "ok": True, "message": "fine", "source": "daily job"}]
        out = {r["dataset"]: r for r in daily.merge_status(pipeline, live)}
        self.assertTrue(out["Option prices"]["ok"])                  # the job's own result wins
        self.assertFalse(out["News (article text)"]["ok"])           # live-only datasets are kept
        self.assertEqual(out["News (article text)"]["source"], "live test")
        self.assertEqual(daily.merge_status(pipeline, live, max_age_hours=0)[0]["dataset"], "Option prices")


if __name__ == "__main__":
    unittest.main()
