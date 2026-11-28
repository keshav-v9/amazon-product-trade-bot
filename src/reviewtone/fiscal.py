"""Fiscal calendars.

Two calendar families cover the basket:

* ``month_end`` - every fiscal quarter ends on a month end, three months apart, anchored on the
  fiscal-year-end month (Logitech: Mar; Helen of Troy: Feb, incl. Feb 29 in leap years).
* ``52_53_week`` - the fiscal year ends on a given weekday closest to an anchor date (YETI: the
  Saturday closest to Dec 31). Q1-Q3 are 13 weeks each; Q4 absorbs the 53rd week when there is one.

Calendars are generated from rules and then *verified against the period-of-report dates of actual
SEC filings* (`verify_against_filings`), so a wrong rule fails loudly instead of silently shifting
quarter boundaries. A fiscal year is named for the calendar year in which it ends, except that a
52/53-week year ending in the first week of January is named for the prior year (YETI FY2020 ended
2021-01-02).
"""

from __future__ import annotations

import bisect
import calendar
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date, timedelta

WEEKDAYS = {"MON": 0, "TUE": 1, "WED": 2, "THU": 3, "FRI": 4, "SAT": 5, "SUN": 6}


@dataclass(frozen=True, order=True)
class FiscalQuarter:
    period_end: date
    period_start: date
    fiscal_year: int
    fiscal_quarter: int

    @property
    def label(self) -> str:
        return f"FY{self.fiscal_year % 100:02d} Q{self.fiscal_quarter}"

    @property
    def key(self) -> str:
        """Sortable id, e.g. '2027Q2'."""
        return f"{self.fiscal_year}Q{self.fiscal_quarter}"

    def contains(self, d: date) -> bool:
        return self.period_start <= d <= self.period_end


def month_end(y: int, m: int) -> date:
    return date(y, m, calendar.monthrange(y, m)[1])


def add_months_end(d: date, months: int) -> date:
    idx = d.year * 12 + (d.month - 1) + months
    return month_end(idx // 12, idx % 12 + 1)


def fiscal_year_label(fy_end: date) -> int:
    if fy_end.month == 1 and fy_end.day <= 7:
        return fy_end.year - 1
    return fy_end.year


def weekday_closest_to(anchor: date, weekday: int) -> date:
    """The given weekday closest to `anchor` (ties impossible: offsets are -3..+3)."""
    diff = (weekday - anchor.weekday()) % 7
    return anchor + timedelta(days=diff) if diff <= 3 else anchor - timedelta(days=7 - diff)


@dataclass(frozen=True)
class CalendarRule:
    kind: str  # "month_end" | "52_53_week"
    fye_month: int
    fye_day: int = 31  # anchor day for 52/53-week rules
    weekday: str = "SAT"  # 52/53-week only

    @classmethod
    def from_spec(cls, kind: str, fy_anchor: str, weekday: str = "SAT") -> CalendarRule:
        """`fy_anchor` is 'MM-DD': the month-end month for month_end calendars, or the anchor date
        whose closest `weekday` ends the year for 52/53-week calendars (YETI: '12-31', SAT)."""
        mm, dd = (int(x) for x in fy_anchor.split("-"))
        if kind == "52_53_week":
            return cls(kind=kind, fye_month=mm, fye_day=dd, weekday=weekday)
        if kind != "month_end":
            raise ValueError(kind)
        return cls(kind="month_end", fye_month=mm)

    def fy_end(self, year: int) -> date:
        """End date of the fiscal year whose anchor falls in calendar `year`."""
        if self.kind == "month_end":
            return month_end(year, self.fye_month)
        anchor = date(
            year, self.fye_month, min(self.fye_day, calendar.monthrange(year, self.fye_month)[1])
        )
        return weekday_closest_to(anchor, WEEKDAYS[self.weekday])


def build_calendar(rule: CalendarRule, start: date, end: date) -> list[FiscalQuarter]:
    """All fiscal quarters overlapping [start, end]."""
    quarters: list[FiscalQuarter] = []
    for year in range(start.year - 1, end.year + 2):
        fy_end = rule.fy_end(year)
        prev_end = rule.fy_end(year - 1)
        label = fiscal_year_label(fy_end)
        if rule.kind == "month_end":
            ends = [add_months_end(prev_end, 3 * q) for q in (1, 2, 3)] + [fy_end]
        else:
            ends = [prev_end + timedelta(weeks=13 * q) for q in (1, 2, 3)] + [fy_end]
        q_start = prev_end + timedelta(days=1)
        for q, q_end in enumerate(ends, start=1):
            quarters.append(FiscalQuarter(q_end, q_start, label, q))
            q_start = q_end + timedelta(days=1)
    quarters.sort()
    return [q for q in quarters if q.period_end >= start and q.period_start <= end]


class FiscalCalendar:
    """Fast date -> fiscal quarter lookup over a precomputed calendar."""

    def __init__(self, quarters: Sequence[FiscalQuarter]):
        self.quarters = sorted(quarters)
        self._ends = [q.period_end for q in self.quarters]
        for a, b in zip(self.quarters, self.quarters[1:], strict=False):
            if b.period_start != a.period_end + timedelta(days=1):
                raise ValueError(f"calendar gap/overlap between {a} and {b}")

    def quarter_of(self, d: date) -> FiscalQuarter | None:
        i = bisect.bisect_left(self._ends, d)
        if i < len(self.quarters) and self.quarters[i].contains(d):
            return self.quarters[i]
        return None

    def by_key(self, key: str) -> FiscalQuarter:
        for q in self.quarters:
            if q.key == key:
                return q
        raise KeyError(key)

    def offset(self, q: FiscalQuarter, n: int) -> FiscalQuarter | None:
        i = self.quarters.index(q) + n
        return self.quarters[i] if 0 <= i < len(self.quarters) else None


def verify_against_filings(
    quarters: Iterable[FiscalQuarter], filing_period_ends: Iterable[date], tolerance_days: int = 0
) -> list[date]:
    """Return filing period-of-report dates that do NOT match a generated quarter end."""
    ends = {q.period_end for q in quarters}
    lo, hi = min(ends), max(ends)
    bad = []
    for d in filing_period_ends:
        if not (lo <= d <= hi):
            continue
        if not any(abs((d - e).days) <= tolerance_days for e in ends):
            bad.append(d)
    return sorted(set(bad))


def first_trading_day_after(d: date, trading_days: Sequence[date] | None = None) -> date:
    """Signal date: first trading day strictly after `d`.

    With a list of actual trading days (from price data) this is exact; without one it falls back to
    the next weekday (holidays then get caught later when joined to prices).
    """
    if trading_days:
        i = bisect.bisect_right(trading_days, d)
        if i < len(trading_days):
            return trading_days[i]
    nxt = d + timedelta(days=1)
    while nxt.weekday() >= 5:
        nxt += timedelta(days=1)
    return nxt
