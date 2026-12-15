"""News collection: company news (Benzinga via Alpaca) and SEC 8-K filings (EDGAR).

Every item is normalised to:
  {id, source, source_label, published_at, headline, summary, url, symbols}
"""
import html
import json
import re
import time
import xml.etree.ElementTree as ET_XML
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

from . import clock, config

CACHE = Path(__file__).resolve().parent.parent / ".cache"
SOURCES = {
    "benzinga": "Company news (Benzinga, via Alpaca)",
    "sec_8k": "SEC 8-K filings (EDGAR)",
}
# 8-K items worth reading: agreements, acquisitions, results, Reg FD, other events.
SEC_ITEMS = {"1.01", "2.01", "2.02", "7.01", "8.01", "5.02", "3.01", "1.02", "2.06"}


def from_alpaca(broker, since: datetime) -> list[dict]:
    out = []
    for n in broker.news(clock.iso(since)):
        syms = [s for s in (n.get("symbols") or []) if s.isalpha() and len(s) <= 5]
        if not syms:
            continue
        out.append({
            "id": f"bz-{n['id']}",
            "source": "benzinga",
            "source_label": SOURCES["benzinga"],
            "published_at": n.get("created_at"),
            "headline": (n.get("headline") or "").strip(),
            "summary": re.sub(r"<[^>]+>", " ", n.get("summary") or "").strip()[:600],
            "url": n.get("url") or "",
            "symbols": syms[:4],
        })
    return out


def _sec_get(url: str) -> requests.Response:
    r = requests.get(url, headers={"User-Agent": config.SEC_USER_AGENT, "Accept-Encoding": "gzip"},
                     timeout=30)
    time.sleep(0.15)  # stay well under SEC's 10 requests/second
    r.raise_for_status()
    return r


def _cik_map() -> dict[str, str]:
    CACHE.mkdir(exist_ok=True)
    f = CACHE / "company_tickers.json"
    if not f.exists() or time.time() - f.stat().st_mtime > 86400:
        f.write_text(_sec_get("https://www.sec.gov/files/company_tickers.json").text, "utf-8")
    data = json.loads(f.read_text("utf-8"))
    out = {}
    for row in data.values():
        out.setdefault(str(row["cik_str"]).zfill(10), row["ticker"].upper())
    return out


def _press_release_text(index_url: str) -> str:
    """Pull the first EX-99 exhibit (the press release) from a filing index page."""
    try:
        page = _sec_get(index_url).text
        m = re.search(r'href="(/Archives/[^"]+)"[^<]*</a></td>\s*<td[^>]*>EX-99', page)
        if not m:
            return ""
        doc = _sec_get("https://www.sec.gov" + m.group(1)).text
        text = html.unescape(re.sub(r"<[^>]+>", " ", doc))
        return re.sub(r"\s+", " ", text).strip()[:3000]
    except Exception:
        return ""


def from_sec(since: datetime, max_exhibits: int = 10) -> list[dict]:
    ns = {"a": "http://www.w3.org/2005/Atom"}
    url = ("https://www.sec.gov/cgi-bin/browse-edgar?action=getcurrent&type=8-K"
           "&company=&dateb=&owner=include&count=100&output=atom")
    root = ET_XML.fromstring(_sec_get(url).content)
    tickers = _cik_map()
    out, fetched = [], 0
    for e in root.findall("a:entry", ns):
        title = e.findtext("a:title", "", ns)
        if not title.startswith("8-K"):
            continue
        updated = clock.parse_ts(e.findtext("a:updated", "", ns))
        if updated < since:
            continue
        m = re.search(r"\((\d{10})\)", title)
        sym = tickers.get(m.group(1)) if m else None
        if not sym or not sym.isalpha():
            continue
        summary = html.unescape(re.sub(r"<[^>]+>", " ", e.findtext("a:summary", "", ns)))
        items = set(re.findall(r"Item (\d\.\d\d)", summary))
        if not items & SEC_ITEMS:
            continue
        link = e.find("a:link", ns).attrib.get("href", "")
        company = re.sub(r"^8-K\s*-\s*", "", title).split(" (")[0]
        body = ""
        if fetched < max_exhibits and items & {"1.01", "2.01", "2.02", "7.01", "8.01"}:
            body = _press_release_text(link)
            fetched += 1
        item_lines = "; ".join(sorted(re.findall(r"Item \d\.\d\d:[^;]+?(?=Item|\Z)", summary)))[:300]
        out.append({
            "id": "sec-" + (e.findtext("a:id", "", ns).split("accession-number=")[-1] or link),
            "source": "sec_8k",
            "source_label": SOURCES["sec_8k"],
            "published_at": clock.iso(updated),
            "headline": f"{company} files 8-K: {item_lines or ', '.join(sorted(items))}",
            "summary": (body or item_lines)[:2500],
            "url": link,
            "symbols": [sym],
        })
    return out


def collect(broker, since: datetime, log) -> list[dict]:
    items: list[dict] = []
    try:
        items += from_alpaca(broker, since)
    except Exception as exc:  # one source failing must not stop the other
        log(f"news: Alpaca news failed: {exc}")
    try:
        items += from_sec(since)
    except Exception as exc:
        log(f"news: SEC EDGAR failed: {exc}")
    return items


def dedupe(items: list[dict], seen_ids: set[str]) -> list[dict]:
    """Drop items already handled, and near-identical headlines about the same stock."""
    out, keys = [], set()
    for it in sorted(items, key=lambda x: x.get("published_at") or ""):
        if it["id"] in seen_ids:
            continue
        key = (it["symbols"][0], re.sub(r"[^a-z]", "", it["headline"].lower())[:60])
        if key in keys:
            continue
        keys.add(key)
        out.append(it)
    return out


def default_since(last_check: str | None) -> datetime:
    """First run of a day looks back over the overnight/pre-market news (18h); later runs from last check."""
    now = clock.now_utc()
    if last_check:
        return max(clock.parse_ts(last_check) - timedelta(minutes=5), now - timedelta(hours=18))
    return now - timedelta(hours=18)
