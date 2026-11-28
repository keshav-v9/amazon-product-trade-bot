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
            cwd=root, capture_output=True, text=True, check=True,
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
                headers={"User-Agent": self._ua or sec_user_agent(), "Accept-Encoding": "gzip, deflate"},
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
        self.log.append({"url": url, "path": str(out.relative_to(PATHS.root)) if out.is_relative_to(PATHS.root) else str(out),
                         "retrieved_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())})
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
