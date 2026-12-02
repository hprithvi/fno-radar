"""Small HTML helpers. Internal links are real URLs opened in the same tab (so browser back/forward and
deep links work); external links always open in a new tab."""
from __future__ import annotations

import html
import re
from datetime import date, datetime
from urllib.parse import urlencode

import streamlit as st

CSS = """
<style>
.block-container{max-width:1100px; padding-top:2.2rem}
.crumbs{font-size:.85rem; color:#566574; margin-bottom:.6rem}
.crumbs a{color:#2C5C85; text-decoration:none} .crumbs a:hover{text-decoration:underline}
.crumbs .sep{margin:0 .4rem; color:#9AA8B5}
.muted{color:#566574; font-size:.9rem}
table.rt{width:100%; border-collapse:collapse; border:none; font-size:.92rem; font-variant-numeric:tabular-nums}
table.rt th, table.rt td{border-left:none !important; border-right:none !important; border-top:none}
table.rt td.nw{white-space:nowrap}
table.rt th{text-align:left; font-weight:600; color:#566574; font-size:.78rem; text-transform:uppercase;
  letter-spacing:.03em; border-bottom:1px solid #C9D1D8; padding:.45rem .5rem}
table.rt td{border-bottom:1px solid #E3E8EC; padding:.5rem .5rem; vertical-align:top}
table.rt td.num, table.rt th.num{text-align:right}
table.rt td.mid, table.rt th.mid{text-align:center}
table.rt a{color:#17212B; text-decoration:none; font-weight:500} table.rt a:hover{color:#2C5C85; text-decoration:underline}
table.rt tr.atm td{background:#EEF3F8; font-weight:600}
.score{font-weight:700}
.dir{white-space:nowrap; font-size:.85rem}
.dir.positive{color:#2F7A45} .dir.negative{color:#B42318} .dir.neutral,.dir.mixed{color:#566574}
.ext::after{content:" \\2197"; font-size:.8em}
.ubar{display:inline-block; width:64px; height:6px; background:#E3E8EC; border-radius:3px; margin-right:.5rem;
  vertical-align:middle; position:relative; overflow:hidden}
.ubar i{position:absolute; left:0; top:0; bottom:0; background:#2C5C85; border-radius:3px}
.ubar.hot i{background:#B42318}
.ubar b{position:absolute; top:-1px; bottom:-1px; width:1px; background:#566574}
h3.sec{margin-top:2rem}
.dot{display:inline-block; width:.55rem; height:.55rem; border-radius:50%; margin-right:.45rem; vertical-align:baseline}
.dot.ok{background:#2F7A45} .dot.warn{background:#A8680E}
.status-line{color:#566574; font-size:.9rem} .status-line a{color:#2C5C85}
</style>
"""


def css() -> None:
    st.markdown(CSS, unsafe_allow_html=True)


def esc(x) -> str:
    return html.escape("" if x is None else str(x))


def href(page: str, **params) -> str:
    q = urlencode({k: v for k, v in params.items() if v not in (None, "")})
    return f"./{page}" + (f"?{q}" if q else "")


def link(url: str, text: str, cls: str = "") -> str:
    return f'<a href="{esc(url)}" target="_self" class="{cls}">{esc(text)}</a>'


def ext(url: str | None, text: str) -> str:
    if not url:
        return esc(text)
    return f'<a href="{esc(url)}" target="_blank" rel="noopener noreferrer" class="ext">{esc(text)}</a>'


def crumbs(parts: list[tuple[str, str | None]]) -> None:
    out = []
    for label, url in parts:
        out.append(link(url, label) if url else f"<span>{esc(label)}</span>")
    st.markdown(f'<div class="crumbs">{"<span class=sep>›</span>".join(out)}</div>', unsafe_allow_html=True)


ARROW = {"positive": "▲ Positive", "negative": "▼ Negative", "neutral": "● Neutral", "mixed": "◆ Mixed"}


def direction(d: str | None) -> str:
    d = d or "neutral"
    return f'<span class="dir {esc(d)}">{ARROW.get(d, esc(d.title()))}</span>'


def ubar(u: float | None) -> str:
    """Utilisation bar with ticks at 80% (exit) and 95% (ban)."""
    if u is None:
        return "—"
    w = max(0.0, min(u, 1.2)) / 1.2 * 100
    hot = " hot" if u >= 0.95 else ""
    return (f'<span class="ubar{hot}"><i style="width:{w:.0f}%"></i><b style="left:{80 / 1.2:.1f}%"></b>'
            f'<b style="left:{95 / 1.2:.1f}%"></b></span>{u * 100:.1f}%')


def pp(x: float | None) -> str:
    """Change in utilisation, in percentage points."""
    return "—" if x is None else f"{x * 100:+.1f} pp"


def pct(x: float | None) -> str:
    return "—" if x is None else f"{x:+.2f}%"


def nice_date(s: str | None) -> str:
    if not s:
        return "—"
    try:
        return datetime.fromisoformat(s).strftime("%-d %b %Y")
    except ValueError:
        return s


def short_date(s: str | None) -> str:
    try:
        return date.fromisoformat(s).strftime("%-d %b")
    except (TypeError, ValueError):
        return s or "—"


def big(n: float | None, digits: int = 2) -> str:
    """Indian units: 1.23 Cr, 4.5 L."""
    if n is None:
        return "—"
    a = abs(n)
    if a >= 1e7:
        return f"{n / 1e7:.{digits}f} Cr"
    if a >= 1e5:
        return f"{n / 1e5:.{digits}f} L"
    return f"{n:,.0f}"


def num(n: float | None, digits: int = 2) -> str:
    return "—" if n is None else f"{n:,.{digits}f}"


def clean_error(msg: str | None) -> str:
    """Make exception text readable on the home page."""
    if not msg:
        return ""
    msg = msg.split(" | ")[0].split("; ")[0]                       # first error only
    msg = re.sub(r"^\d{4}-\d{2}-\d{2}: ", "", msg)
    msg = re.sub(r"requests\.exceptions\.|urllib3\.exceptions\.|Failed: ", "", msg)
    msg = re.sub(r"\(Caused by .*", "", msg)
    msg = re.sub(r"HTTPSConnectionPool\(host='([^']+)'.*", r"could not reach \1", msg)
    msg = re.sub(r"(\d{3}) Client Error: ([\w ]+?) for url: https?://(?:www\.)?([^/\s]+)\S*", r"\3 returned \1 \2", msg)
    msg = re.sub(r"(\d{3}) Server Error: ([\w ]+?) for url: https?://(?:www\.)?([^/\s]+)\S*", r"\3 returned \1 \2", msg)
    msg = re.sub(r"^(HTTPError|ConnectionError|ReadTimeout|ConnectTimeout): ", "", msg)
    return msg.strip().rstrip(":")[:200]


def availability(status: dict, only: set[str] | None = None) -> None:
    """One warning listing each dataset that failed in the latest daily run."""
    bad = [r for r in status.get("datasets", []) if not r["ok"] and (only is None or r["dataset"] in only)]
    if not bad:
        return
    lines = [f"- **{r['dataset']}** data is not available" + (f" — {clean_error(r.get('message'))}" if r.get("message") else "")
             for r in bad]
    st.warning("\n".join(lines), icon=":material/error:")


def _weekdays_since(day: date) -> int:
    today = date.today()
    return sum(1 for k in range(1, (today - day).days + 1) if date.fromordinal(day.toordinal() + k).weekday() < 5)


def health(status: dict, payload: dict) -> list[str]:
    """Problems worth flagging, in plain words. Empty when everything is current."""
    issues = []
    gen = status.get("generated_at")
    if not gen:
        return ["The daily job has not run yet."]
    if _weekdays_since(datetime.fromisoformat(gen).date()) > 1:
        issues.append(f"Data was last refreshed on {nice_date(gen)}; the daily job may have failed since.")
    if payload.get("events_from") and payload.get("events_from") != payload.get("as_of"):
        issues.append(f"Every event source failed in the latest run, so events are from {nice_date(payload['events_from'])}.")
    bad = [r for r in status.get("datasets", []) if not r["ok"]]
    if bad:
        issues.append(f"{len(bad)} source{'s' if len(bad) > 1 else ''} unavailable in the latest run: "
                      + ", ".join(r["dataset"] for r in bad) + ".")
    return issues


def status_line(status: dict, payload: dict) -> str:
    """One quiet line for Home: a dot, a short summary and a link to the Data status page."""
    gen = status.get("generated_at") or payload.get("generated_at")
    when = f"updated {nice_date(gen)}, {gen[11:16]}" if gen else "not yet updated"
    issues = health(status, payload)
    bad = sum(1 for r in status.get("datasets", []) if not r["ok"])
    if not issues:
        return (f'<span class="dot ok"></span>All data current · {when} · '
                f'{link(href("status"), "Data status")}')
    label = f"{bad} source{'s' if bad != 1 else ''} unavailable" if bad and len(issues) == 1 else "Data needs attention"
    return f'<span class="dot warn"></span>{when} · {link(href("status"), label + " ›")}'
