"""Pull readable body text from an article page. Paywalled pages fall back to the feed description."""
from __future__ import annotations

from bs4 import BeautifulSoup

from fetchers.base import get, session

MIN_BODY_CHARS = 400


def body_text(html: str) -> str:
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "noscript", "header", "footer", "nav", "aside", "form", "figure"]):
        tag.decompose()
    root = soup.find("article") or soup.find(attrs={"itemprop": "articleBody"}) or soup
    paras = []
    for p in root.find_all("p"):
        text = " ".join(p.get_text(" ").split())
        if len(text) >= 60 and not text.lower().startswith(("also read", "read more", "disclaimer", "subscribe", "catch all")):
            paras.append(text)
        if len(paras) >= 40:
            break
    return "\n".join(paras)


def fetch_body(url: str) -> tuple[str, bool]:
    """Returns (text, full_text_available)."""
    try:
        resp = get(session(), url)
    except Exception:
        return "", False
    text = body_text(resp.text)
    return (text, True) if len(text) >= MIN_BODY_CHARS else ("", False)
