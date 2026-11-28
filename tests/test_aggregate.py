from datetime import date

import numpy as np
import pandas as pd
import pytest

from reviewtone.aggregate import add_baseline, aggregate_all, assign_quarters, quarterly_stats
from reviewtone.fiscal import CalendarRule, FiscalCalendar, build_calendar

LOGI = FiscalCalendar(
    build_calendar(
        CalendarRule.from_spec("month_end", "03-31"), date(2024, 1, 1), date(2027, 12, 31)
    )
)


def _reviews(spec):
    """spec: list of (review_date, tones) -> scored product reviews for LOGI."""
    rows = []
    for d, tones in spec:
        for i, t in enumerate(tones):
            rows.append(
                {
                    "review_id": f"{d}-{i}",
                    "ticker": "LOGI",
                    "product_family": "M510",
                    "parent_asin": "B003NR57BY",
                    "review_date": d,
                    "rating": 3 + t,
                    "is_product_review": True,
                    "tone_llm": t,
                    "tags": "",
                }
            )
    return assign_quarters(pd.DataFrame(rows), {"LOGI": LOGI})


# The video's pilot: FY27 Q2 mean 0.667 from 6 reviews; prior quarter means 0.545, 0.727, 1.250, 1.000.
VIDEO = [
    (date(2025, 8, 1), [1] * 6 + [0] * 5),  # FY26 Q2: 6/11 = 0.545 (11 reviews)
    (date(2025, 11, 1), [1] * 8 + [0] * 3),  # FY26 Q3: 8/11 = 0.727 (11 reviews)
    (date(2026, 2, 1), [2, 1, 1, 1]),  # FY26 Q4: 5/4  = 1.250 (4 reviews)
    (date(2026, 5, 1), [1]),  # FY27 Q1: 1/1  = 1.000 (1 review)
    (date(2026, 8, 1), [2, 1, 1, 0, 0, 0]),  # FY27 Q2: 4/6  = 0.667 (6 reviews)
]


def test_video_worked_example_reproduced_and_flagged_sparse():
    df = _reviews(VIDEO)
    q = add_baseline(quarterly_stats(df, ["ticker"], "tone_llm"), ["ticker"], min_n=30, theta=0.25)
    row = q.loc[q["quarter_label"] == "FY27 Q2"].iloc[0]
    assert row["n_product_reviews"] == 6
    assert round(row["mean_tone"], 3) == 0.667
    assert round(row["baseline"], 3) == 0.881
    assert row["baseline"] == pytest.approx((6 / 11 + 8 / 11 + 1.25 + 1.0) / 4)
    assert round(row["delta"], 3) == -0.214
    # The pilot ran on 6, 4 and 1 reviews: the pipeline must refuse to call this a signal.
    assert not row["eligible"]
    assert row["signal_status"] == "insufficient_data"
    assert "n_t=6<30" in row["sparse_reason"]
    assert "t-1:n=1" in row["sparse_reason"] and "t-2:n=4" in row["sparse_reason"]
    # and with θ=0.25 it would not even be a negative swing
    assert not row["negative_swing"]


def test_weighted_baseline():
    df = _reviews(VIDEO)
    q = add_baseline(quarterly_stats(df, ["ticker"], "tone_llm"), ["ticker"], min_n=30)
    row = q.loc[q["quarter_label"] == "FY27 Q2"].iloc[0]
    # weighted by review count: (6 + 8 + 5 + 1) / (11 + 11 + 4 + 1)
    assert row["baseline_weighted"] == pytest.approx(20 / 27)


def test_eligible_negative_swing_and_missing_quarter():
    spec = [
        (date(2025, 8, 1), [1] * 40),
        (date(2025, 11, 1), [1] * 40),
        (date(2026, 2, 1), [1] * 40),
        (date(2026, 5, 1), [1] * 40),
        (date(2026, 8, 1), [0] * 40),
    ]
    q = add_baseline(
        quarterly_stats(_reviews(spec), ["ticker"], "tone_llm"), ["ticker"], min_n=30, theta=0.25
    )
    row = q.loc[q["quarter_label"] == "FY27 Q2"].iloc[0]
    assert row["eligible"] and row["negative_swing"] and row["signal_status"] == "negative_swing"
    assert row["delta"] == pytest.approx(-1.0)
    # drop FY26 Q4 entirely -> baseline undefined for FY27 Q2
    spec2 = [s for s in spec if s[0] != date(2026, 2, 1)]
    q2 = add_baseline(
        quarterly_stats(_reviews(spec2), ["ticker"], "tone_llm"), ["ticker"], min_n=30
    )
    r2 = q2.loc[q2["quarter_label"] == "FY27 Q2"].iloc[0]
    assert (
        np.isnan(r2["baseline"])
        and not r2["eligible"]
        and "no reviews in t-2" in r2["sparse_reason"]
    )


def test_delta_exactly_minus_theta_is_a_swing():
    spec = [
        (date(2025, 8, 1), [1] * 40),
        (date(2025, 11, 1), [1] * 40),
        (date(2026, 2, 1), [1] * 40),
        (date(2026, 5, 1), [1] * 40),
        (date(2026, 8, 1), [1] * 30 + [0] * 10),
    ]  # mean 0.75 -> delta -0.25
    q = add_baseline(
        quarterly_stats(_reviews(spec), ["ticker"], "tone_llm"), ["ticker"], min_n=30, theta=0.25
    )
    assert q.loc[q["quarter_label"] == "FY27 Q2", "negative_swing"].item()


def test_provisional_quarter_never_signals():
    spec = [
        (date(2025, 8, 1), [1] * 40),
        (date(2025, 11, 1), [1] * 40),
        (date(2026, 2, 1), [1] * 40),
        (date(2026, 5, 1), [1] * 40),
        (date(2026, 8, 1), [-2] * 40),
    ]
    q = add_baseline(
        quarterly_stats(_reviews(spec), ["ticker"], "tone_llm"),
        ["ticker"],
        min_n=30,
        cutoff=date(2026, 8, 15),
    )
    row = q.loc[q["quarter_label"] == "FY27 Q2"].iloc[0]
    assert row["provisional"] and not row["eligible"] and row["signal_status"] == "provisional"


def test_seller_only_counted_but_excluded_from_tone():
    df = _reviews([(date(2026, 8, 1), [2, 2])])
    extra = df.iloc[[0]].assign(review_id="s", is_product_review=False, tone_llm=np.nan)
    q = quarterly_stats(pd.concat([df, extra]), ["ticker"], "tone_llm")
    r = q.iloc[0]
    assert (r["n_records"], r["n_product_reviews"], r["n_seller_only"], r["mean_tone"]) == (
        3,
        2,
        1,
        2.0,
    )


def test_aggregate_all_levels_and_measures():
    df = _reviews(VIDEO)
    df["tone_stars"] = df["rating"] - 3
    out = aggregate_all(df, cutoff=date(2026, 9, 30), measures=["llm", "stars"])
    assert set(out["measure"]) == {"llm", "stars"}
    assert set(out["level"]) == {"company", "product_family", "parent_asin"}
    comp = out[
        (out.measure == "llm") & (out.level == "company") & (out.quarter_label == "FY27 Q2")
    ].iloc[0]
    assert round(comp["fe_delta"], 3) == -0.214  # one family -> family-equal == pooled
