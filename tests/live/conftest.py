"""Records each live test's outcome per dataset to data/status/live_tests.json (read by the daily job and the app)."""
from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
OUT = ROOT / "data" / "status" / "live_tests.json"
_results: dict[str, dict] = {}


def pytest_runtest_logreport(report):
    if report.when == "call" or (report.when == "setup" and not report.passed):
        ds = dict(report.user_properties).get("dataset")
        if not ds:
            return
        if report.skipped:          # a switched-off dataset (e.g. MCX) is not a failure and isn't listed
            return
        msg = None
        if report.failed:
            crash = getattr(report.longrepr, "reprcrash", None)
            msg = (crash.message if crash else str(report.longrepr)).strip().splitlines()[0][:300]
        prev = _results.get(ds)
        ok = report.passed
        if prev and not prev["ok"]:          # one failing test marks the whole dataset as failing
            return
        _results[ds] = {"dataset": ds, "ok": ok, "test": report.nodeid, "message": msg}


def pytest_runtest_setup(item):
    m = item.get_closest_marker("dataset")
    if m:
        item.user_properties.append(("dataset", m.args[0]))


def pytest_sessionfinish(session, exitstatus):
    if not _results:
        return
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps({"run_at": datetime.now().isoformat(timespec="seconds"),
                               "results": sorted(_results.values(), key=lambda r: r["dataset"])}, indent=1),
                   encoding="utf-8")
