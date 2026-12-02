#!/usr/bin/env python3
"""Local server for the dashboard with on-demand lookups.

  python serve.py              # http://127.0.0.1:8765 , opens the dashboard
  python serve.py --sample     # synthetic OI and no live news (demo only)
  python serve.py --port 9000 --no-open

Endpoints (localhost only):
  GET /api/health
  GET /api/news?id=<item id>[&refresh=1]
  GET /api/oi?symbol=<TICKER>
"""
from __future__ import annotations

import argparse
import json
import logging
import mimetypes
import sys
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from news.service import get_news  # noqa: E402
from oi.service import get_oi  # noqa: E402

log = logging.getLogger("fno-radar")
STATE = {"sample": False, "items": {}, "mtime": 0.0}
_items_lock = threading.Lock()


def items_by_id() -> dict:
    path = ROOT / "data" / "items.json"
    if not path.exists():
        return {}
    with _items_lock:
        mtime = path.stat().st_mtime
        if mtime != STATE["mtime"]:
            data = json.loads(path.read_text(encoding="utf-8"))
            STATE["items"] = {i["id"]: i for i in data.get("items", []) + data.get("unassigned", [])}
            STATE["mtime"] = mtime
        return STATE["items"]


class Handler(BaseHTTPRequestHandler):
    server_version = "FnoRadar/1.0"

    def log_message(self, fmt, *args):
        log.info("http %s", fmt % args)

    def _send(self, code: int, body: bytes, ctype: str):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")  # lets the file:// dashboard call the API
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code: int, payload: dict):
        self._send(code, json.dumps(payload, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

    def do_GET(self):  # noqa: N802
        url = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(url.query).items()}
        try:
            if url.path == "/api/health":
                return self._json(200, {"ok": True, "sample": STATE["sample"]})
            if url.path == "/api/news":
                item = items_by_id().get(q.get("id", ""))
                if not item:
                    return self._json(404, {"error": "Item not found. Re-run run_all.py and reload the dashboard."})
                if STATE["sample"]:
                    return self._json(200, {"item_id": item["id"], "articles": [], "summary": [], "errors": [],
                                            "sample": True})
                return self._json(200, get_news(item, refresh=q.get("refresh") == "1"))
            if url.path == "/api/oi":
                sym = q.get("symbol", "").strip().upper()
                if not sym:
                    return self._json(400, {"error": "symbol is required"})
                return self._json(200, get_oi(sym, sample=STATE["sample"]))
            return self._static(url.path)
        except Exception as exc:  # never crash the server on one bad lookup
            log.exception("request failed")
            return self._json(500, {"error": f"{type(exc).__name__}: {exc}"})

    def _static(self, path: str):
        if path in ("/", ""):
            path = "/web/dashboard.html"
        target = (ROOT / path.lstrip("/")).resolve()
        allowed = [(ROOT / "web").resolve(), (ROOT / "data").resolve()]
        if not any(str(target).startswith(str(a)) for a in allowed) or not target.is_file():
            return self._send(404, b"Not found", "text/plain")
        ctype = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        return self._send(200, target.read_bytes(), ctype)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--sample", action="store_true", help="synthetic OI, no live news (demo)")
    ap.add_argument("--no-open", action="store_true", help="don't open the browser")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    STATE["sample"] = args.sample
    if not (ROOT / "web" / "dashboard.html").exists():
        sys.exit("web/dashboard.html not found. Run: python run_all.py")
    server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    url = f"http://127.0.0.1:{args.port}/"
    log.info("Serving %s%s  (Ctrl+C to stop)", url, "  [sample mode]" if args.sample else "")
    if not args.no_open:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
