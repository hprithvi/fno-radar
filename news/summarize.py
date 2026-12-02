"""Extractive summary across the chosen articles: score sentences by issue relevance and corpus salience."""
from __future__ import annotations

from collections import Counter

from .text import sentences, token_set, tokens


def summarize(docs: list[dict], issue_terms: set[str], n: int = 5, per_doc: int = 2, max_words: int = 45) -> list[dict]:
    """docs: [{ref, text}] -> [{text, ref}] in reading order."""
    corpus = Counter(t for d in docs for t in set(tokens(d["text"])))
    candidates = []
    for d in docs:
        for pos, sent in enumerate(sentences(d["text"])):
            words = sent.split()
            if not (8 <= len(words) <= max_words) or sent.endswith("?"):
                continue
            toks = token_set(sent)
            if not toks:
                continue
            salience = sum(corpus[t] for t in toks) / len(toks)          # shared across sources = central
            focus = len(toks & issue_terms)                                 # about the issue
            lead = 1.25 if pos < 3 else 1.0
            candidates.append({"ref": d["ref"], "pos": pos, "text": sent, "toks": toks,
                               "score": (1.5 * focus + salience) * lead})
    candidates.sort(key=lambda c: -c["score"])
    chosen, per = [], Counter()
    for c in candidates:
        if len(chosen) == n:
            break
        if per[c["ref"]] >= per_doc:
            continue
        if any(len(c["toks"] & x["toks"]) / len(c["toks"] | x["toks"]) > 0.5 for x in chosen):
            continue
        chosen.append(c)
        per[c["ref"]] += 1
    chosen.sort(key=lambda c: (c["ref"], c["pos"]))
    return [{"text": c["text"], "ref": c["ref"]} for c in chosen]
