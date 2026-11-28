"""SEC EDGAR access: rate-limited, cached, and gated on the pre-registration for outcome data.

* Every raw response is stored once under data/raw/sec/{YYYY-MM-DD}/ and reused on later calls
  (pass ``refresh=True`` to deliberately take a new dated snapshot, e.g. in the weekly run).
* Requests carry the SEC_USER_AGENT header and stay under the configured requests/second.
* Outcome endpoints (XBRL company facts) call ``require_prereg()`` first: they refuse to run unless
  the ``prereg-v1`` git tag exists and PREREGISTRATION.md's frozen section is unchanged since it.
"""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
import threading
import time
from datetime import date
from pathlib import Path
from typing import Any

import httpx
from tenacity import retry, retry_if_exception_type, stop_after_attempt, wait_exponential

from reviewtone.config import PATHS, ROOT, sec_user_agent, settings

TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
SUBMISSIONS_URL = "https://data.sec.gov/submissions/CIK{cik:010d}.json"
SUBMISSIONS_PAGE_URL = "https://data.sec.gov/submissions/{name}"
FACTS_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json"
ARCHIVE_URL = "https://www.sec.gov/Archives/edgar/data/{cik}/{acc_nodash}/{doc}"
PREREG_TAG = "prereg-v1"


class PreregistrationError(RuntimeError):
    pass


def require_prereg(root: Path = ROOT) -> None:
    """Raise unless prereg-v1 is tagged and the frozen part of PREREGISTRATION.md is unchanged."""
    try:
        tagged = subprocess.run(
            ["git", "show", f"{PREREG_TAG}:PREREGISTRATION.md"],
            cwd=root,
            capture_output=True,
            text=True,
            check=True,
        ).stdout
    except subprocess.CalledProcessError as e:
        raise PreregistrationError(
            f"git tag {PREREG_TAG} not found: commit and tag PREREGISTRATION.md before pulling outcomes"
        ) from e
    current = (root / "PREREGISTRATION.md").read_text()
    marker = "## Amendments"
    if tagged.split(marker)[0] != current.split(marker)[0]:
        raise PreregistrationError(
            "PREREGISTRATION.md changed above '## Amendments' since prereg-v1; "
            "put changes in a dated amendment instead"
        )


class _RateLimiter:
    def __init__(self, per_second: float):
        self.min_interval = 1.0 / per_second
        self._lock = threading.Lock()
        self._last = 0.0

    def wait(self) -> None:
        with self._lock:
            now = time.monotonic()
            delay = self._last + self.min_interval - now
            if delay > 0:
                time.sleep(delay)
            self._last = time.monotonic()


class SecClient:
    def __init__(self, raw_dir: Path | None = None, user_agent: str | None = None):
        self.raw_root = raw_dir or (PATHS.raw / "sec")
        self.raw_root.mkdir(parents=True, exist_ok=True)
        self._ua = user_agent
        self._limiter = _RateLimiter(settings()["sec"]["max_requests_per_second"])
        self._client: httpx.Client | None = None
        self.n_requests = 0
        self.log: list[dict[str, Any]] = []

    # -- plumbing ---------------------------------------------------------------------------
    @property
    def client(self) -> httpx.Client:
        if self._client is None:
            self._client = httpx.Client(
                headers={
                    "User-Agent": self._ua or sec_user_agent(),
                    "Accept-Encoding": "gzip, deflate",
                },
                timeout=60.0,
                follow_redirects=True,
            )
        return self._client

    @staticmethod
    def _cache_name(url: str) -> str:
        tail = re.sub(r"[^A-Za-z0-9._-]+", "_", url.split("://", 1)[1])[-120:]
        return f"{hashlib.sha256(url.encode()).hexdigest()[:12]}_{tail}"

    def _cached(self, url: str) -> Path | None:
        name = self._cache_name(url)
        hits = sorted(self.raw_root.glob(f"*/{name}"))
        return hits[-1] if hits else None

    @retry(
        retry=retry_if_exception_type((httpx.TransportError, httpx.HTTPStatusError)),
        wait=wait_exponential(multiplier=1, min=1, max=30),
        stop=stop_after_attempt(5),
        reraise=True,
    )
    def _fetch(self, url: str) -> bytes:
        self._limiter.wait()
        r = self.client.get(url)
        self.n_requests += 1
        if r.status_code == 404:
            raise FileNotFoundError(url)
        if r.status_code in (429, 500, 502, 503, 504):
            r.raise_for_status()
        r.raise_for_status()
        return r.content

    def get(self, url: str, refresh: bool = False) -> bytes:
        hit = None if refresh else self._cached(url)
        if hit is not None:
            return hit.read_bytes()
        body = self._fetch(url)
        out = self.raw_root / date.today().isoformat() / self._cache_name(url)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(body)
        self.log.append(
            {
                "url": url,
                "path": str(out.relative_to(PATHS.root))
                if out.is_relative_to(PATHS.root)
                else str(out),
                "retrieved_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            }
        )
        return body

    def get_json(self, url: str, refresh: bool = False) -> Any:
        return json.loads(self.get(url, refresh=refresh))

    def cached_path(self, url: str) -> Path | None:
        return self._cached(url)

    # -- endpoints ---------------------------------------------------------------------------
    def company_tickers(self, refresh: bool = False) -> dict[str, dict[str, Any]]:
        data = self.get_json(TICKERS_URL, refresh=refresh)
        return {row["ticker"]: row for row in data.values()}

    def submissions(self, cik: int, refresh: bool = False) -> dict[str, Any]:
        """Filing index with all historical pages merged into one 'recent'-shaped table."""
        main = self.get_json(SUBMISSIONS_URL.format(cik=cik), refresh=refresh)
        recent = {k: list(v) for k, v in main["filings"]["recent"].items()}
        for page in main["filings"].get("files", []):
            extra = self.get_json(SUBMISSIONS_PAGE_URL.format(name=page["name"]))
            for k in recent:
                recent[k].extend(extra.get(k, [""] * len(extra["accessionNumber"])))
        main["filings_all"] = recent
        return main

    def company_facts(self, cik: int, refresh: bool = False) -> dict[str, Any]:
        require_prereg()
        return self.get_json(FACTS_URL.format(cik=cik), refresh=refresh)

    def document(self, cik: int, accession: str, doc: str) -> bytes:
        url = ARCHIVE_URL.format(cik=cik, acc_nodash=accession.replace("-", ""), doc=doc)
        return self.get(url)


def filings_frame(sub: dict[str, Any]):
    import pandas as pd

    df = pd.DataFrame(sub["filings_all"])
    for c in ("filingDate", "reportDate", "acceptanceDateTime"):
        if c in df:
            df[c] = pd.to_datetime(df[c], errors="coerce")
    return df


# ------------------------------------------------------------------------------ revenue
REVENUE_COLUMNS = [
    "company",
    "ticker",
    "cik",
    "fiscal_year",
    "fiscal_quarter",
    "period_start",
    "period_end",
    "revenue_usd",
    "currency",
    "concept",
    "form",
    "accession",
    "filed_date",
    "derived",
    "yoy_growth",
    "source_url",
]


def _facts_for(facts: dict, concept: str) -> list[dict]:
    for taxonomy in ("us-gaap", "ifrs-full"):
        node = facts.get("facts", {}).get(taxonomy, {}).get(concept)
        if node:
            for unit, rows in node.get("units", {}).items():
                if unit in ("USD", "JPY", "EUR", "CHF"):
                    return [dict(r, unit=unit, taxonomy=taxonomy) for r in rows]
    return []


def quarterly_revenue(
    facts: dict,
    calendar,
    ticker: str,
    company: str,
    cik: int,
    concepts: list[str] | None = None,
    tolerance_days: int = 7,
) -> tuple:
    """Point-in-time quarterly revenue from XBRL company facts.

    * Q1-Q3: 3-month duration facts (80-100 days) whose end date is within `tolerance_days` of a
      fiscal quarter end; the first-filed value is kept (what the market knew first).
    * Q4: the annual (350-380 day) fact minus Q1+Q2+Q3 of the same fiscal year, `derived=True`,
      dated by the annual filing.
    * Concepts are tried in priority order per quarter; the one used is recorded.
    Returns (revenue DataFrame, restatements DataFrame).
    """
    import pandas as pd

    concepts = concepts or settings()["sec"]["revenue_concepts"] + ["Revenue"]
    quarters = calendar.quarters
    ends = {q.period_end: q for q in quarters}

    def match(end):
        for d in range(tolerance_days + 1):
            for sign in (1, -1):
                q = ends.get(end + pd.Timedelta(days=sign * d).to_pytimedelta())
                if q:
                    return q
        return None

    q_rows, a_rows, restated = {}, {}, []
    for concept in concepts:
        for r in _facts_for(facts, concept):
            if "start" not in r:
                continue
            start, end = date.fromisoformat(r["start"]), date.fromisoformat(r["end"])
            days = (end - start).days
            q = match(end)
            if q is None:
                continue
            rec = {
                "val": float(r["val"]),
                "filed": date.fromisoformat(r["filed"]),
                "form": r.get("form"),
                "accn": r.get("accn"),
                "concept": concept,
                "unit": r["unit"],
            }
            target = (
                q_rows
                if 80 <= days <= 100
                else a_rows
                if 350 <= days <= 380 and q.fiscal_quarter == 4
                else None
            )
            if target is None:
                continue
            key = q.key
            cur = target.get(key)
            if cur is None:
                target[key] = rec
            elif cur["concept"] == concept:
                if rec["filed"] < cur["filed"]:
                    target[key] = rec
                if abs(rec["val"] - cur["val"]) > 0.5 and rec["accn"] != cur["accn"]:
                    restated.append(
                        {
                            "ticker": ticker,
                            "quarter_key": key,
                            "concept": concept,
                            "first_value": min(rec, cur, key=lambda x: x["filed"])["val"],
                            "later_value": max(rec, cur, key=lambda x: x["filed"])["val"],
                            "later_filed": max(rec["filed"], cur["filed"]),
                            "accession": rec["accn"],
                        }
                    )
            # a lower-priority concept never overrides a higher-priority one

    by_key = {q.key: q for q in quarters}
    rows = []
    for key, rec in q_rows.items():
        q = by_key[key]
        if q.fiscal_quarter == 4:
            continue
        rows.append(_rev_row(company, ticker, cik, q, rec, derived=False))
    for key, ann in a_rows.items():
        q = by_key[key]
        parts = [q_rows.get(f"{q.fiscal_year}Q{i}") for i in (1, 2, 3)]
        if any(p is None for p in parts):
            continue
        rec = dict(
            ann,
            val=ann["val"] - sum(p["val"] for p in parts),
            filed=max([ann["filed"], *[p["filed"] for p in parts]]),
        )
        rows.append(_rev_row(company, ticker, cik, q, rec, derived=True))
    df = pd.DataFrame(rows, columns=[c for c in REVENUE_COLUMNS if c != "yoy_growth"] + ["q_index"])
    df = add_yoy(df)
    return df[REVENUE_COLUMNS + ["q_index"]], pd.DataFrame(restated)


def _rev_row(company, ticker, cik, q, rec, derived):
    return {
        "company": company,
        "ticker": ticker,
        "cik": cik,
        "fiscal_year": q.fiscal_year,
        "fiscal_quarter": q.fiscal_quarter,
        "period_start": q.period_start,
        "period_end": q.period_end,
        "revenue_usd": rec["val"],
        "currency": rec["unit"],
        "concept": rec["concept"],
        "form": rec["form"],
        "accession": rec["accn"],
        "filed_date": rec["filed"],
        "derived": derived,
        "source_url": FACTS_URL.format(cik=cik),
        "q_index": q.fiscal_year * 4 + q.fiscal_quarter - 1,
    }


def add_yoy(df):
    """yoy_growth_t = revenue_t / revenue_{t-4} − 1 (same fiscal quarter, prior year)."""
    df = df.sort_values(["ticker", "q_index"]).copy()
    look = {
        (t, i): v for t, i, v in zip(df["ticker"], df["q_index"], df["revenue_usd"], strict=True)
    }
    df["yoy_growth"] = [
        (v / look[(t, i - 4)] - 1) if (t, i - 4) in look and look[(t, i - 4)] else float("nan")
        for t, i, v in zip(df["ticker"], df["q_index"], df["revenue_usd"], strict=True)
    ]
    return df
