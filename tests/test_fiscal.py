from datetime import date

import pytest

from reviewtone.fiscal import (
    CalendarRule,
    FiscalCalendar,
    build_calendar,
    first_trading_day_after,
    fiscal_year_label,
    verify_against_filings,
    weekday_closest_to,
)


def cal(kind, anchor, weekday="SAT"):
    rule = CalendarRule.from_spec(kind, anchor, weekday)
    return FiscalCalendar(build_calendar(rule, date(2015, 1, 1), date(2028, 12, 31)))


class TestLogitech:
    """FYE Mar 31: Q1 Apr-Jun, Q2 Jul-Sep, Q3 Oct-Dec, Q4 Jan-Mar; FY named for the year it ends."""

    c = cal("month_end", "03-31")

    @pytest.mark.parametrize(
        "d, label, start, end",
        [
            (date(2026, 4, 1), "FY27 Q1", date(2026, 4, 1), date(2026, 6, 30)),
            (date(2026, 8, 15), "FY27 Q2", date(2026, 7, 1), date(2026, 9, 30)),
            (date(2026, 12, 31), "FY27 Q3", date(2026, 10, 1), date(2026, 12, 31)),
            (date(2027, 3, 31), "FY27 Q4", date(2027, 1, 1), date(2027, 3, 31)),
            (date(2026, 3, 31), "FY26 Q4", date(2026, 1, 1), date(2026, 3, 31)),
        ],
    )
    def test_quarters(self, d, label, start, end):
        q = self.c.quarter_of(d)
        assert (q.label, q.period_start, q.period_end) == (label, start, end)

    def test_fy27_spans_apr26_to_mar27(self):
        fy27 = [q for q in self.c.quarters if q.fiscal_year == 2027]
        assert fy27[0].period_start == date(2026, 4, 1)
        assert fy27[-1].period_end == date(2027, 3, 31)


class TestHelenOfTroy:
    """FYE last day of February, including Feb 29 in leap years."""

    c = cal("month_end", "02-28")

    def test_leap_year_end(self):
        q = self.c.quarter_of(date(2024, 2, 29))
        assert (q.fiscal_year, q.fiscal_quarter, q.period_end) == (2024, 4, date(2024, 2, 29))
        assert self.c.quarter_of(date(2024, 3, 1)).label == "FY25 Q1"

    def test_quarter_ends(self):
        ends = [q.period_end for q in self.c.quarters if q.fiscal_year == 2023]
        assert ends == [date(2022, 5, 31), date(2022, 8, 31), date(2022, 11, 30), date(2023, 2, 28)]


class TestYeti52_53:
    """FY ends on the Saturday closest to Dec 31; Q1-Q3 are 13 weeks; Q4 absorbs week 53."""

    c = cal("52_53_week", "12-31", "SAT")

    def test_year_ends(self):
        ends = {q.fiscal_year: q.period_end for q in self.c.quarters if q.fiscal_quarter == 4}
        assert ends[2019] == date(2019, 12, 28)
        assert ends[2020] == date(2021, 1, 2)  # named for prior year: ends in first week of Jan
        assert ends[2021] == date(2022, 1, 1)
        assert ends[2022] == date(2022, 12, 31)
        assert ends[2023] == date(2023, 12, 30)

    def test_53_week_year_has_14_week_q4(self):
        fy20 = [q for q in self.c.quarters if q.fiscal_year == 2020]
        lengths = [(q.period_end - q.period_start).days + 1 for q in fy20]
        assert lengths == [91, 91, 91, 98]
        assert fy20[0].period_start == date(2019, 12, 29)
        assert fy20[0].period_end == date(2020, 3, 28)

    def test_matches_filing_dates(self):
        # period-of-report dates from YETI 10-Q/10-K filings
        filings = [
            date(2022, 4, 2),
            date(2022, 7, 2),
            date(2022, 10, 1),
            date(2022, 12, 31),
            date(2023, 4, 1),
            date(2023, 7, 1),
            date(2023, 9, 30),
            date(2023, 12, 30),
        ]
        assert verify_against_filings(self.c.quarters, filings) == []

    def test_verify_flags_mismatch(self):
        assert verify_against_filings(self.c.quarters, [date(2023, 3, 31)]) == [date(2023, 3, 31)]


def test_calendar_is_contiguous():
    for kind, anchor in [("month_end", "03-31"), ("month_end", "02-28"), ("52_53_week", "12-31")]:
        qs = cal(kind, anchor).quarters
        assert all(
            b.period_start.toordinal() == a.period_end.toordinal() + 1
            for a, b in zip(qs, qs[1:], strict=False)
        )


def test_weekday_closest_and_labels():
    assert weekday_closest_to(date(2020, 12, 31), 5) == date(2021, 1, 2)
    assert fiscal_year_label(date(2021, 1, 2)) == 2020
    assert fiscal_year_label(date(2027, 3, 31)) == 2027


def test_signal_date_is_next_trading_day():
    assert first_trading_day_after(date(2026, 9, 30)) == date(2026, 10, 1)
    assert first_trading_day_after(date(2023, 6, 30)) == date(2023, 7, 3)  # Fri -> Mon
    days = [date(2023, 7, 3), date(2023, 7, 5)]  # Jul 4 holiday
    assert first_trading_day_after(date(2023, 7, 3), days) == date(2023, 7, 5)
