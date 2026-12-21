"""Which events are about the F&O ban. Home keeps these out of the scored event list and shows them
in the F&O ban section instead. Shared by the pipeline (sets item["fo_ban"]) and the app (falls back
to the same test for items.json files written before the flag existed)."""
from __future__ import annotations

import re

# "F&O ban", "FnO ban", "derivatives ban", "ban period", "ban list", "securities in ban",
# "market-wide position limit", "MWPL". Plain "ban" is not enough: "Delhi bans construction" is not an F&O ban.
BAN_RX = re.compile(
    r"\b(?:f\s*&\s*o|fno|derivatives?)\s+ban\b"
    r"|\bban\s+(?:period|list)\b"
    r"|\bsecurities\s+in\s+(?:the\s+)?ban\b"
    r"|\bmarket[-\s]wide\s+position\s+limits?\b"
    r"|\bmwpl\b",
    re.IGNORECASE,
)


def is_fo_ban(item: dict) -> bool:
    if "fo_ban" in item:
        return bool(item["fo_ban"])
    if (item.get("impact") or {}).get("overall", {}).get("rule") == "fo_ban":
        return True
    return bool(BAN_RX.search(f"{item.get('title', '')} {item.get('summary', '')}"))
