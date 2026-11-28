"""End-to-end run on a tiny synthetic fixture with no network access."""

import gzip
import json
from collections.abc import Sequence
from datetime import date, timedelta

import numpy as np
import pandas as pd
import pytest
import yaml

from reviewtone import config
from reviewtone.config import ROOT
from reviewtone.schemas import ToneResult
from reviewtone.score.base import ScoredBatch, Scorer

SNAP = "2026-01-01"

UNIVERSE = {
    "companies": [
        {
            "company": "Logitech",
            "ticker": "LOGI",
            "cik": 1032975,
            "exchange": "Nasdaq",
            "filer_type": "10-K",
            "fiscal_year_end": "0331",
            "calendar": "month_end",
            "fy_anchor": "03-31",
            "sector_etf": "XLY",
            "storefronts": [],
            "brands": [{"name": "Logitech", "stores": ["Logitech"]}],
        },
        {
            "company": "YETI",
            "ticker": "YETI",
            "cik": 1670592,
            "exchange": "NYSE",
            "filer_type": "10-K",
            "fiscal_year_end": "1230",
            "calendar": "52_53_week",
            "fy_anchor": "12-31",
            "fy_weekday": "SAT",
            "sector_etf": "XLY",
            "storefronts": [],
            "brands": [{"name": "YETI", "stores": ["YETI"]}],
        },
    ]
}


class FakeScorer(Scorer):
    """Deterministic offline scorer: tone from the text marker, seller-only on 'box'."""

    name = "claude_code"

    @property
    def model_version(self) -> str:
        return f"{self.model}@fake"

    def score_batch(self, reviews: Sequence) -> ScoredBatch:
        out = []
        for r in reviews:
            if "box" in r.body:
                out.append(
                    ToneResult(
                        id=r.id,
                        tone=None,
                        confidence=1,
                        is_product_review=False,
                        seller_only_reason="packaging_damage",
                    )
                )
            else:
                t = int(r.body.split("tone=")[1].split()[0])
                out.append(
                    ToneResult(
                        id=r.id,
                        tone=t,
                        confidence=0.9,
                        is_product_review=True,
                        tags=["performance_features"],
                    )
                )
        return ScoredBatch(out, self.model, self.model_version, 0.0)


def _write_gz(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(path, "wt") as f:
        for r in rows:
            f.write(json.dumps(r) + "\n")


@pytest.fixture
def env(tmp_path, monkeypatch):
    data, outputs, runs = tmp_path / "data", tmp_path / "outputs", tmp_path / "runs"
    monkeypatch.setenv("RT_DATA", str(data))
    monkeypatch.setenv("RT_OUTPUTS", str(outputs))
    monkeypatch.setenv("RT_RUNS", str(runs))
    (tmp_path / "universe.yaml").write_text(yaml.safe_dump(UNIVERSE))
    monkeypatch.setenv("RT_UNIVERSE", str(tmp_path / "universe.yaml"))
    s = yaml.safe_load((ROOT / "config" / "settings.yaml").read_text())
    s["evaluation"].update(permutations=200, bootstrap_reps=199)
    (tmp_path / "settings.yaml").write_text(yaml.safe_dump(s))
    monkeypatch.setenv("RT_SETTINGS", str(tmp_path / "settings.yaml"))
    config.universe.cache_clear()
    config.settings.cache_clear()
    import reviewtone.score.base as base

    monkeypatch.setattr(
        base,
        "get_scorer",
        lambda name=None, model=None, prompt=None: FakeScorer(
            model or "claude-haiku-5-5", prompt or base.Prompt.load()
        ),
    )
    rng = np.random.default_rng(1)
    raw = data / "raw" / "mcauley" / SNAP
    meta = [
        {
            "parent_asin": "P1",
            "store": "Logitech",
            "title": "Logitech M510 Wireless Mouse",
            "main_category": "Electronics",
            "average_rating": "4.5",
            "rating_number": "1000",
            "details": {"Brand": "Logitech"},
        },
        {
            "parent_asin": "P2",
            "store": "Logitech",
            "title": "Logitech M185 Wireless Mouse",
            "main_category": "Electronics",
            "average_rating": "4.4",
            "rating_number": "500",
            "details": {},
        },
        {
            "parent_asin": "P3",
            "store": "YETI",
            "title": "YETI Rambler 20 oz Tumbler",
            "main_category": "Sports",
            "average_rating": "4.8",
            "rating_number": "800",
            "details": {},
        },
        {
            "parent_asin": "P4",
            "store": "Shark Industrial",
            "title": "Not SharkNinja",
            "rating_number": "50",
            "details": {},
        },
    ]
    _write_gz(raw / "meta_categories" / "meta_Electronics.jsonl.gz", meta)
    reviews, d, k = [], date(2018, 1, 1), 0
    while d <= date(2023, 6, 30):
        for asin in ("P1", "P2", "P3", "P4"):
            for _ in range(6):
                k += 1
                dip = asin in ("P1", "P2") and date(2021, 1, 1) <= d <= date(2021, 3, 31)
                tone = int(rng.choice([-2, -1]) if dip else rng.choice([0, 1, 2]))
                body = "the box was crushed" if k % 17 == 0 else f"review tone={tone} text"
                ts = (
                    int(
                        pd.Timestamp(d + timedelta(days=int(rng.integers(0, 28)))).timestamp()
                        * 1000
                    )
                    + k
                )
                reviews.append(
                    {
                        "rating": float(tone + 3),
                        "title": "t",
                        "text": body,
                        "images": [],
                        "asin": asin + "c",
                        "parent_asin": asin,
                        "user_id": f"U{k}",
                        "timestamp": ts,
                        "helpful_vote": 0,
                        "verified_purchase": True,
                    }
                )
        d = (pd.Timestamp(d) + pd.offsets.MonthBegin(1)).date()
    _write_gz(raw / "review_categories" / "Electronics.jsonl.gz", reviews)
    yield tmp_path
    config.universe.cache_clear()
    config.settings.cache_clear()


def _outcome_fixtures(processed, calendars):
    rows = []
    for t, cal in calendars.items():
        for q in cal.quarters:
            if date(2017, 1, 1) <= q.period_end <= date(2023, 12, 31):
                i = q.fiscal_year * 4 + q.fiscal_quarter - 1
                rows.append(
                    {
                        "company": t,
                        "ticker": t,
                        "cik": 1,
                        "fiscal_year": q.fiscal_year,
                        "fiscal_quarter": q.fiscal_quarter,
                        "period_start": q.period_start,
                        "period_end": q.period_end,
                        "revenue_usd": 100 + i % 7 * 5,
                        "currency": "USD",
                        "concept": "Revenues",
                        "form": "10-Q",
                        "accession": "x",
                        "filed_date": q.period_end + timedelta(days=35),
                        "derived": False,
                        "source_url": "",
                        "q_index": i,
                    }
                )
    from reviewtone.outcomes.sec import add_yoy

    add_yoy(pd.DataFrame(rows)).to_csv(processed / "revenue.csv", index=False)
    er = [
        {
            "ticker": r["ticker"],
            "quarter_key": f"{r['fiscal_year']}Q{r['fiscal_quarter']}",
            "period_end": r["period_end"],
            "announce_datetime": "",
            "announce_date": r["period_end"] + timedelta(days=28),
            "after_close": True,
            "source_form": "8-K",
            "accession": "y",
            "source": "8-K 2.02",
        }
        for r in rows
    ]
    pd.DataFrame(er).to_csv(processed / "earnings_dates.csv", index=False)
    days = pd.bdate_range("2016-01-01", "2024-06-30")
    rng = np.random.default_rng(2)
    pr = []
    for t in ("LOGI", "YETI", "SPY", "XLY"):
        px = 100 * np.exp(np.cumsum(rng.normal(0, 0.01, len(days))))
        pr.append(pd.DataFrame({"date": days.date, "ticker": t, "adj_close": px}))
    pd.concat(pr).to_csv(processed / "prices.csv", index=False)


@pytest.mark.integration
def test_pipeline_end_to_end_offline(env, monkeypatch):
    import socket

    def no_net(*a, **k):
        raise RuntimeError("network access attempted in offline test")

    monkeypatch.setattr(socket, "create_connection", no_net)
    from reviewtone import pipeline as p

    products = p.step_products(snapshot=SNAP)
    assert set(products["ticker"]) == {"LOGI", "YETI"}  # "Shark Industrial" not mapped to anything
    reviews = p.step_collect_mcauley(snapshot=SNAP)
    assert reviews["review_id"].is_unique and len(reviews) > 0
    sample = p.step_sample()
    assert sample.groupby(["ticker", "quarter_key"]).size().max() <= 200
    p.step_score()
    q1 = p.step_aggregate()
    q2 = p.step_aggregate()
    pd.testing.assert_frame_equal(q1, q2)  # rerun from cache is identical
    comp = q1[(q1.measure == "llm") & (q1.level == "company") & (q1.ticker == "LOGI")]
    # the engineered dip in calendar Q1 2021 = Logitech FY21 Q4 must be flagged as a negative swing
    assert comp.set_index("quarter_label").loc["FY21 Q4", "signal_status"] == "negative_swing"
    assert (comp["n_seller_only"] > 0).any()

    _outcome_fixtures(env / "data" / "processed", p.calendars())
    v = p.step_evaluate()
    ev = pd.read_csv(env / "data" / "processed" / "evaluation.csv")
    assert ev["lookahead_ok"].all()
    assert (
        (pd.to_datetime(ev["signal_date"]) < pd.to_datetime(ev["filed_t1"]))
        .where(ev["filed_t1"].notna(), True)
        .all()
    )
    assert set(ev["status"]) <= {
        "hit",
        "miss",
        "false_negative",
        "true_negative",
        "insufficient_data",
        "provisional",
        "outcome_unavailable",
        "excluded",
    }
    assert (
        (env / "outputs" / "backtest_summary.md").exists()
        and "verdict" in json.dumps(v).lower()
        or "success" in v
    )
    out = p.step_report_outputs()
    html = (env / "outputs" / "dashboard.html").read_text()
    assert "Research only — not investment advice" in html and "LOGI" in html and out["charts"] > 0
