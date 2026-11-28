"""Paths, settings and universe loading. Everything reads config through here."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml
from dotenv import load_dotenv

ROOT = Path(os.environ.get("RT_ROOT", Path(__file__).resolve().parents[2]))
load_dotenv(ROOT / ".env", override=False)


@dataclass(frozen=True)
class Paths:
    root: Path = ROOT

    @property
    def config(self) -> Path:
        return self.root / "config"

    @property
    def data(self) -> Path:
        return Path(os.environ.get("RT_DATA", self.root / "data"))

    @property
    def raw(self) -> Path:
        return self.data / "raw"

    @property
    def processed(self) -> Path:
        return self.data / "processed"

    @property
    def cache(self) -> Path:
        return self.data / "cache"

    @property
    def outputs(self) -> Path:
        return Path(os.environ.get("RT_OUTPUTS", self.root / "outputs"))

    @property
    def charts(self) -> Path:
        return self.outputs / "charts"

    @property
    def runs(self) -> Path:
        return Path(os.environ.get("RT_RUNS", self.root / "runs"))

    def ensure(self) -> None:
        for p in (self.raw, self.processed, self.cache, self.outputs, self.charts, self.runs):
            p.mkdir(parents=True, exist_ok=True)


PATHS = Paths()


@lru_cache
def settings() -> dict[str, Any]:
    path = Path(os.environ.get("RT_SETTINGS", PATHS.config / "settings.yaml"))
    with open(path) as f:
        return yaml.safe_load(f)


@dataclass
class Brand:
    name: str
    stores: list[str]
    since: date | None = None  # first date reviews count toward the company (acquisitions)
    until: date | None = None  # last date (divestitures)
    category_files: list[str] | None = None  # restrict to these McAuley category files
    title_include: str | None = None  # case-insensitive regex the listing title must match
    title_exclude: str | None = None  # ...and must not match (split/licensed brand names)
    note: str = ""

    def admits(self, category_file: str | None, title: str | None) -> bool:
        import re

        if self.category_files and category_file not in self.category_files:
            return False
        t = title or ""
        if self.title_include and not re.search(self.title_include, t, re.I):
            return False
        return not (self.title_exclude and re.search(self.title_exclude, t, re.I))


@dataclass
class Company:
    company: str
    ticker: str
    cik: int
    exchange: str
    filer_type: str  # "10-K" or "20-F"
    fiscal_year_end: str  # MMDD as reported by EDGAR submissions feed (latest)
    calendar: str  # "month_end" or "52_53_week"
    fy_anchor: str  # "MM-DD" (see fiscal.CalendarRule.from_spec)
    sector_etf: str
    storefronts: list[str]
    brands: list[Brand]
    fy_weekday: str = "SAT"
    amazon_exposure_note: str = ""
    evaluation_status: str = "included"  # or "excluded_outcomes:<reason>"
    notes: str = ""
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def store_names(self) -> list[str]:
        return [s for b in self.brands for s in b.stores]

    def calendar_rule(self):
        from reviewtone.fiscal import CalendarRule

        return CalendarRule.from_spec(self.calendar, self.fy_anchor, self.fy_weekday)

    def fiscal_calendar(self, start: date = date(2012, 1, 1), end: date = date(2028, 12, 31)):
        from reviewtone.fiscal import FiscalCalendar, build_calendar

        return FiscalCalendar(build_calendar(self.calendar_rule(), start, end))


def _to_date(v: Any) -> date | None:
    if v in (None, ""):
        return None
    if isinstance(v, date):
        return v
    return date.fromisoformat(str(v))


@lru_cache
def universe() -> list[Company]:
    path = Path(os.environ.get("RT_UNIVERSE", PATHS.config / "universe.yaml"))
    with open(path) as f:
        raw = yaml.safe_load(f)
    out: list[Company] = []
    for c in raw["companies"]:
        brands = [
            Brand(
                name=b["name"],
                stores=b.get("stores", [b["name"]]),
                since=_to_date(b.get("since")),
                until=_to_date(b.get("until")),
                category_files=b.get("category_files"),
                title_include=b.get("title_include"),
                title_exclude=b.get("title_exclude"),
                note=b.get("note", ""),
            )
            for b in c["brands"]
        ]
        known = {f for f in Company.__dataclass_fields__ if f not in ("brands", "extra")}
        kwargs = {k: v for k, v in c.items() if k in known}
        kwargs["fiscal_year_end"] = str(kwargs["fiscal_year_end"]).zfill(4)
        out.append(
            Company(
                **kwargs,
                brands=brands,
                extra={k: v for k, v in c.items() if k not in known and k != "brands"},
            )
        )
    return out


def company(ticker: str) -> Company:
    for c in universe():
        if c.ticker == ticker:
            return c
    raise KeyError(ticker)


def sec_user_agent() -> str:
    ua = os.environ.get("SEC_USER_AGENT", "").strip()
    if not ua or "@" not in ua:
        raise RuntimeError(
            "SEC_USER_AGENT is not set. Add `SEC_USER_AGENT=Your Name you@example.com` to .env "
            "(SEC fair-access policy requires a real contact)."
        )
    return ua
