"""get_news(item): search -> rank -> extract -> summarise, cached on disk."""
from __future__ import annotations

import json
import logging
import time
from datetime import date

from pipeline import config

from . import extract, rank, search, summarize

log = logging.getLogger("fno-radar")
CACHE = config.ROOT / "cache" / "news"


def get_news(item: dict, refresh: bool = False, today: date | None = None) -> dict:
    cfg = config.load("news")
    today = today or date.today()
    CACHE.mkdir(parents=True, exist_ok=True)
    path = CACHE / f"{item['id']}.json"
    if path.exists() and not refresh and time.time() - path.stat().st_mtime < cfg["cache_hours"] * 3600:
        return {**json.loads(path.read_text(encoding="utf-8")), "cached": True}

    terms = search.issue_terms(item)
    query = search.google_query(terms)
    errors, candidates = [], []
    try:
        candidates += search.search_google(query)
    except Exception as exc:
        errors.append(f"Google News: {type(exc).__name__}: {str(exc)[:120]}")
    try:
        candidates += search.publisher_feeds()
    except Exception as exc:
        errors.append(f"Publisher feeds: {exc}")

    top = rank.pick(candidates, terms, today, k=cfg["top_k"])
    search.resolve_google_links(top)
    docs = []
    for ref, art in enumerate(top, 1):
        text, full = extract.fetch_body(art["url"]) if "news.google.com" not in art["url"] else ("", False)
        art["full_text"] = full
        docs.append({"ref": ref, "text": text or f"{art['title']}. {art.get('description', '')}"})
    summary = summarize.summarize(docs, terms["all"], n=cfg["summary_sentences"],
                                  per_doc=cfg["max_sentences_per_article"], max_words=cfg["max_sentence_words"])
    result = {
        "item_id": item["id"], "query": query, "fetched_at": time.strftime("%Y-%m-%d %H:%M"),
        "candidates": len(candidates), "errors": errors,
        "articles": [{k: a.get(k) for k in ("title", "url", "publisher", "published", "description", "full_text", "relevance")} for a in top],
        "summary": summary,
    }
    if top:  # don't cache empty results; they're usually transient failures
        path.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    return {**result, "cached": False}
