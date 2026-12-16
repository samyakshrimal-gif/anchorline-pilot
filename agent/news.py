"""News and filings the system follows.

Sources (the system's own choice, per the brief):
  * alpaca_news   - Benzinga newswire via Alpaca's news API: company press releases,
                    earnings, guidance, M&A, FDA, analyst actions. Tagged with tickers.
  * sec_8k        - SEC EDGAR live feed of 8-K filings (material events the company is
                    legally required to disclose). Primary source, slower and terser.
  * fed_press     - Federal Reserve press releases (macro). Traded only via broad ETFs.

Each item is normalised to:
  {id, source, headline, summary, url, published, symbols[], extra{}}
"""
import hashlib
import re
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone

import requests

from .config import SEC_USER_AGENT

SEC_8K_FEED = ("https://www.sec.gov/cgi-bin/browse-edgar?action=getcurrent&type=8-K"
               "&company=&dateb=&owner=include&start=0&count=100&output=atom")
SEC_TICKERS = "https://www.sec.gov/files/company_tickers.json"
FED_FEED = "https://www.federalreserve.gov/feeds/press_all.xml"

MACRO_ETFS = ["SPY", "QQQ", "IWM", "TLT", "XLF"]

# 8-K items worth reading; the rest (e.g. 5.07 shareholder votes, 9.01 exhibits) are noise.
SEC_ITEMS = {
    "1.01": "Entry into a material definitive agreement",
    "1.02": "Termination of a material definitive agreement",
    "2.01": "Completion of acquisition or disposition of assets",
    "2.02": "Results of operations and financial condition",
    "2.05": "Costs associated with exit or disposal activities",
    "2.06": "Material impairments",
    "3.01": "Notice of delisting",
    "4.02": "Non-reliance on previously issued financial statements",
    "5.02": "Departure or appointment of directors or officers",
    "7.01": "Regulation FD disclosure",
    "8.01": "Other events",
}

ATOM = "{http://www.w3.org/2005/Atom}"


def _hash(*parts):
    return hashlib.sha1("|".join(parts).encode()).hexdigest()[:16]


def from_alpaca(raw_items):
    out = []
    for n in raw_items:
        syms = [s for s in (n.get("symbols") or []) if s and len(s) <= 6]
        if not syms:
            continue
        out.append({
            "id": f"alp-{n.get('id')}",
            "source": "alpaca_news",
            "publisher": (n.get("source") or "benzinga").lower(),
            "headline": (n.get("headline") or "").strip(),
            "summary": re.sub(r"<[^>]+>", "", n.get("summary") or "").strip()[:600],
            "url": n.get("url") or "",
            "published": n.get("created_at") or n.get("updated_at"),
            "symbols": syms[:5],
            "extra": {"author": n.get("author")},
        })
    return out


LAST_ERR = {}


def fetch_sec_tickers(session=None):
    """CIK -> ticker map. Cached in state/ for a day so SEC is asked at most once a day
    (re-downloading it every run gets the shared GitHub runner IPs rate-limited)."""
    import json, time
    from .config import STATE
    cache = STATE / "sec_tickers.json"
    try:
        if cache.exists() and time.time() - cache.stat().st_mtime < 86400:
            return json.load(open(cache))
    except Exception:
        pass
    s = session or requests
    try:
        r = s.get(SEC_TICKERS, headers={"User-Agent": SEC_USER_AGENT}, timeout=20)
        if r.status_code != 200:
            LAST_ERR["sec_tickers"] = f"HTTP {r.status_code}"
            raise ValueError(r.status_code)
        m = {str(v["cik_str"]).zfill(10): v["ticker"].upper() for v in r.json().values()}
        json.dump(m, open(cache, "w"))
        return m
    except Exception:
        try:
            return json.load(open(cache))          # stale is better than nothing
        except Exception:
            return {}


def parse_sec_atom(xml_text, cik_to_ticker, since: datetime):
    out = []
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return out
    for e in root.findall(f"{ATOM}entry"):
        title = (e.findtext(f"{ATOM}title") or "").strip()
        updated = e.findtext(f"{ATOM}updated") or ""
        link_el = e.find(f"{ATOM}link")
        link = link_el.get("href") if link_el is not None else ""
        summary = re.sub(r"<[^>]+>", " ", e.findtext(f"{ATOM}summary") or "")
        m = re.search(r"\((\d{10})\)", title)
        if not m:
            continue
        ticker = cik_to_ticker.get(m.group(1))
        if not ticker:
            continue
        try:
            ts = datetime.fromisoformat(updated)
        except ValueError:
            continue
        if ts < since:
            continue
        items = re.findall(r"Item (\d\.\d\d)", summary)
        relevant = [i for i in items if i in SEC_ITEMS]
        if not relevant:
            continue
        company = re.sub(r"^8-K(/A)?\s*-\s*", "", title).split("(")[0].strip()
        out.append({
            "id": f"sec-{_hash(link)}",
            "source": "sec_8k",
            "publisher": "sec.gov",
            "headline": f"{company} 8-K: " + "; ".join(SEC_ITEMS[i] for i in relevant),
            "summary": " ".join(summary.split())[:400],
            "url": link,
            "published": ts.astimezone(timezone.utc).isoformat(),
            "symbols": [ticker],
            "extra": {"items": relevant},
        })
    return out


def fetch_sec_8k(since, session=None):
    """Raises on failure so the run log shows why SEC returned nothing."""
    s = session or requests
    tickers = fetch_sec_tickers(s)
    if not tickers:
        raise RuntimeError(f"SEC ticker map unavailable ({LAST_ERR.get('sec_tickers', 'no response')})")
    r = s.get(SEC_8K_FEED, headers={"User-Agent": SEC_USER_AGENT}, timeout=20)
    r.raise_for_status()
    return parse_sec_atom(r.text, tickers, since)


def parse_fed_rss(xml_text, since: datetime):
    out = []
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return out
    for it in root.iter("item"):
        title = (it.findtext("title") or "").strip()
        link = (it.findtext("link") or "").strip()
        pub = it.findtext("pubDate") or ""
        try:
            ts = datetime.strptime(pub.strip(), "%a, %d %b %Y %H:%M:%S %Z").replace(tzinfo=timezone.utc)
        except ValueError:
            continue
        if ts < since:
            continue
        out.append({
            "id": f"fed-{_hash(link or title)}",
            "source": "fed_press",
            "publisher": "federalreserve.gov",
            "headline": title,
            "summary": (it.findtext("description") or "").strip()[:400],
            "url": link,
            "published": ts.isoformat(),
            "symbols": MACRO_ETFS,
            "extra": {"macro": True},
        })
    return out


def fetch_fed(since, session=None):
    s = session or requests
    try:
        r = s.get(FED_FEED, headers={"User-Agent": SEC_USER_AGENT}, timeout=20)
        r.raise_for_status()
    except Exception:
        return []
    return parse_fed_rss(r.text, since)


def gather(broker, since: datetime, seen: set, blocked_sources=()):
    """Collect fresh, unseen items from every source. A failing source is skipped,
    never fatal."""
    items, errors = [], {}
    if "alpaca_news" not in blocked_sources:
        try:
            items += from_alpaca(broker.news(since.strftime("%Y-%m-%dT%H:%M:%SZ")))
        except Exception as e:
            errors["alpaca_news"] = str(e)[:200]
    if "sec_8k" not in blocked_sources:
        try:
            items += fetch_sec_8k(since)
        except Exception as e:
            errors["sec_8k"] = str(e)[:200]
    if "fed_press" not in blocked_sources:
        try:
            items += fetch_fed(since)
        except Exception as e:
            errors["fed_press"] = str(e)[:200]
    raw = {}
    for it in items:
        raw[it["source"]] = raw.get(it["source"], 0) + 1
    LAST_ERR["raw_counts"] = raw
    fresh, ids = [], set()
    for it in items:
        if it["id"] in seen or it["id"] in ids or not it["headline"]:
            continue
        ids.add(it["id"])
        fresh.append(it)
    return fresh, errors


def default_since(hours=18):
    return datetime.now(timezone.utc) - timedelta(hours=hours)
