from datetime import date

import numpy as np
import pandas as pd
import pytest

from reviewtone.collect.mcauley import normalize, review_id
from reviewtone.config import Brand
from reviewtone.evaluate import ols_fe_wild_cluster, two_by_two, wilson
from reviewtone.fiscal import CalendarRule, FiscalCalendar, build_calendar
from reviewtone.outcomes.sec import add_yoy, quarterly_revenue
from reviewtone.products import family_key
from reviewtone.schemas import ToneResult
from reviewtone.weekly import append_rows

LOGI_CAL = FiscalCalendar(
    build_calendar(
        CalendarRule.from_spec("month_end", "03-31"), date(2019, 1, 1), date(2024, 12, 31)
    )
)


# ---------------------------------------------------------------- products / brands
def test_family_key_collapses_relistings_not_part_numbers():
    a = family_key("Logitech", "Logitech 910-002235 Wireless Mouse M185 910-002235", None)
    b = family_key("Logitech", "Logitech M185 Wireless Mouse, Grey (910-002255)", None)
    assert a == b == "Logitech|model:m185"
    assert family_key(
        "Tide", "Tide PODS Laundry Detergent, Spring Meadow, 81 count", None
    ) == family_key("Tide", "Tide PODS Laundry Detergent, Spring Meadow, 42 count", None)


def test_split_brand_rules():
    braun_pg = Brand("Braun (shaving)", ["Braun"], title_include="shaver|epilator")
    braun_hele = Brand("Braun (health)", ["Braun"], title_include="thermometer")
    t1, t2 = "Braun Series 9 Electric Shaver", "Braun ThermoScan 7 Ear Thermometer"
    assert braun_pg.admits("Beauty", t1) and not braun_hele.admits("Beauty", t1)
    assert braun_hele.admits("Health", t2) and not braun_pg.admits("Health", t2)
    rem = Brand(
        "Remington",
        ["Remington"],
        category_files=["Beauty_and_Personal_Care"],
        title_exclude=r"\bgun|rifle",
    )
    assert not rem.admits("Sports_and_Outdoors", "Remington gun cleaning kit")


# ---------------------------------------------------------------- dedupe
def test_review_dedupe_across_child_and_duplicate_parent_asins(tmp_path):
    base = {
        "rating": 2.0,
        "title": "Double click",
        "text": "Started double clicking",
        "user_id": "U1",
        "timestamp": 1_600_000_000_000,
        "helpful_vote": 0,
        "verified_purchase": True,
    }
    rows = [
        dict(base, asin="CHILD1", parent_asin="P1"),
        dict(base, asin="CHILD2", parent_asin="P1"),
        dict(base, asin="X", parent_asin="P2"),  # duplicate parent listing sharing the review pool
        dict(base, user_id="U2", asin="CHILD1", parent_asin="P1"),
    ]  # different person, same words
    f = tmp_path / "Electronics__x.parquet"
    pd.DataFrame(rows).to_parquet(f)
    prods = pd.DataFrame(
        {
            "parent_asin": ["P1", "P2"],
            "company": "Logitech",
            "ticker": "LOGI",
            "brand": "Logitech",
            "product_family": "Logitech|model:m185",
            "rating_count_at_discovery": [100, 50],
        }
    )
    out = normalize([f], prods, tmp_path)
    assert len(out) == 2
    assert set(out["parent_asin"]) == {"P1"}  # kept from the listing with most ratings
    assert out["review_id"].iloc[0] == review_id(
        "U1", 1_600_000_000_000, "Double click", "Started double clicking"
    ) or out["review_id"].iloc[1] == review_id(
        "U1", 1_600_000_000_000, "Double click", "Started double clicking"
    )


# ---------------------------------------------------------------- scorer schema
def test_tone_result_consistency():
    r = ToneResult(
        id="a", tone=1, confidence=0.9, is_product_review=False, tags=["other"], rationale="x " * 40
    )
    assert r.tone is None and r.seller_only_reason == "other" and len(r.rationale.split()) == 20
    with pytest.raises(ValueError):
        ToneResult(id="b", tone=None, confidence=0.5, is_product_review=True)
    with pytest.raises(ValueError):
        ToneResult(id="c", tone=3, confidence=0.5, is_product_review=True)


# ---------------------------------------------------------------- revenue
def _fact(start, end, val, filed, form="10-Q", accn="a"):
    return {"start": start, "end": end, "val": val, "filed": filed, "form": form, "accn": accn}


def _facts(rows):
    return {
        "facts": {
            "us-gaap": {
                "RevenueFromContractWithCustomerExcludingAssessedTax": {"units": {"USD": rows}}
            }
        }
    }


def test_q4_derivation_and_point_in_time():
    rows = [
        _fact("2022-04-01", "2022-06-30", 100, "2022-07-25"),
        _fact("2022-07-01", "2022-09-30", 110, "2022-10-25"),
        _fact("2022-10-01", "2022-12-31", 150, "2023-01-25"),
        _fact("2022-04-01", "2023-03-31", 480, "2023-05-20", form="10-K", accn="k"),
        # restated Q1 in a later filing: first-filed value must win
        _fact("2022-04-01", "2022-06-30", 105, "2023-07-25", accn="later"),
    ]
    rev, restated = quarterly_revenue(_facts(rows), LOGI_CAL, "LOGI", "Logitech", 1)
    q4 = rev[(rev.fiscal_year == 2023) & (rev.fiscal_quarter == 4)].iloc[0]
    assert q4["revenue_usd"] == 480 - (100 + 110 + 150) and bool(q4["derived"])
    q1 = rev[(rev.fiscal_year == 2023) & (rev.fiscal_quarter == 1)].iloc[0]
    assert q1["revenue_usd"] == 100 and str(q1["filed_date"]) == "2022-07-25"
    assert len(restated) == 1 and restated.iloc[0]["later_value"] == 105


def test_yoy_growth_math():
    df = pd.DataFrame(
        {"ticker": "X", "q_index": [0, 1, 2, 3, 4, 5], "revenue_usd": [100, 100, 100, 100, 110, 90]}
    )
    out = add_yoy(df)
    assert np.isnan(out["yoy_growth"].iloc[3])
    assert out["yoy_growth"].iloc[4] == pytest.approx(0.10)
    assert out["yoy_growth"].iloc[5] == pytest.approx(-0.10)


# ---------------------------------------------------------------- statistics
def test_wilson_known_value():
    lo, hi = wilson(8, 10)
    assert lo == pytest.approx(0.4902, abs=1e-3) and hi == pytest.approx(0.9433, abs=1e-3)


def test_two_by_two_counts():
    d = pd.DataFrame(
        {
            "negative_swing": [True, True, True, False, False, False],
            "outcome_a_decel": [True, True, False, True, False, False],
        }
    )
    r = two_by_two(d, "llm", "primary")
    assert (r.hits, r.misses, r.false_neg, r.true_neg) == (2, 1, 1, 2)
    assert r.hit_rate == pytest.approx(2 / 3) and r.base_rate == pytest.approx(0.5)


def test_wild_cluster_detects_strong_effect_and_not_noise():
    rng = np.random.default_rng(0)
    n = 12 * 8
    d = pd.DataFrame(
        {
            "ticker": np.repeat([f"C{i}" for i in range(12)], 8),
            "delta": rng.normal(size=n),
            "s": rng.normal(size=n),
            "ln": rng.normal(size=n),
        }
    )
    d["y"] = 0.8 * d["delta"] + rng.normal(scale=0.3, size=n)
    assert ols_fe_wild_cluster(d, "y", "delta", ["s", "ln"], reps=999)["p_wild"] < 0.01
    d["y"] = rng.normal(size=n)
    assert ols_fe_wild_cluster(d, "y", "delta", ["s", "ln"], reps=999)["p_wild"] > 0.05


# ---------------------------------------------------------------- append-only
def test_append_only_never_changes_existing_rows(tmp_path):
    p = tmp_path / "signals_log.csv"
    cols, key = ["run_date", "ticker", "delta"], ["run_date", "ticker"]
    assert (
        append_rows(p, [{"run_date": "2026-11-23", "ticker": "LOGI", "delta": -0.1}], cols, key)
        == 1
    )
    before = p.read_bytes()
    # rerun same day: idempotent, nothing appended
    assert (
        append_rows(p, [{"run_date": "2026-11-23", "ticker": "LOGI", "delta": 9.9}], cols, key) == 0
    )
    assert p.read_bytes() == before
    # next week: appended, and the old bytes are an unchanged prefix
    assert (
        append_rows(p, [{"run_date": "2026-11-30", "ticker": "LOGI", "delta": -0.3}], cols, key)
        == 1
    )
    assert p.read_bytes().startswith(before)
