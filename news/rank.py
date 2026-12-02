"""Rank candidate articles by relevance to the issue, then pick the top k from distinct publishers where possible."""
from __future__ import annotations

import math
from datetime import date

from .text import token_set


def relevance(article: dict, terms: dict, today: date) -> float:
    title = article["title"].lower()
    body = f"{article['title']} {article.get('description', '')}".lower()
    s = 0.0
    s += 3.0 * sum(1 for p in terms["phrases"] if p.lower() in body)
    s += 3.0 * sum(1 for n in terms["names"] if n.lower() in body)
    s += 1.0 * len(token_set(title) & terms["all"])
    s += 0.4 * len(token_set(article.get("description", "")) & terms["all"])
    if article.get("published"):
        age = max(0, (today - date.fromisoformat(article["published"])).days)
        s *= 0.6 + 0.4 * math.pow(0.5, age / 21)
    return round(s, 2)


def _similar(a: str, b: str) -> bool:
    x, y = token_set(a), token_set(b)
    return bool(x and y) and len(x & y) / len(x | y) > 0.6


def pick(candidates: list[dict], terms: dict, today: date, k: int = 3, min_score: float = 2.0) -> list[dict]:
    for c in candidates:
        c["relevance"] = relevance(c, terms, today)
    pool = sorted((c for c in candidates if c["relevance"] >= min_score), key=lambda c: -c["relevance"])
    chosen: list[dict] = []
    for pass_distinct in (True, False):          # prefer different publishers first
        for c in pool:
            if len(chosen) == k:
                break
            if c in chosen or any(_similar(c["title"], x["title"]) for x in chosen):
                continue
            if pass_distinct and any(c["domain"] == x["domain"] for x in chosen):
                continue
            chosen.append(c)
    return chosen
