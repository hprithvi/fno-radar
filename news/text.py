"""Tokenising helpers shared by ranking and summarising."""
from __future__ import annotations

import re

STOP = set("""a an the and or of to in on for with by from at as is are was were be been being this that these those it its
into over under about after before than then there their they them he she his her we our you your i not no nor but if so
such can could may might will would shall should has have had do does did also more most less least very new says said
per via amid against upon within without between during while which who whom whose what when where why how all any both
each few other some own same only just up down out off again further once here illustrative ltd limited india indian rs
crore lakh year years month months week weeks day days today percent cent""".split())

WORD = re.compile(r"[a-z][a-z0-9&\-]{2,}")


def tokens(text: str) -> list[str]:
    return [w for w in WORD.findall((text or "").lower()) if w not in STOP]


def token_set(text: str) -> set[str]:
    return set(tokens(text))


SENT_SPLIT = re.compile(r"(?<=[.!?])[\"'”’)]?\s+(?=[A-Z0-9\"“‘(])")


def sentences(text: str) -> list[str]:
    return [s.strip() for s in SENT_SPLIT.split(re.sub(r"\s+", " ", text or "")) if s.strip()]
