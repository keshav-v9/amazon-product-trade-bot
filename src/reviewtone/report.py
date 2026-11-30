"""outputs/REPORT.md, generated from the current state of the pipeline outputs."""

from __future__ import annotations

import json
from datetime import UTC, datetime

import pandas as pd

from reviewtone.config import PATHS, universe


def _coverage_table(q: pd.DataFrame, cutoff) -> list[str]:
    c = q[(q["measure"] == "llm") & (q["level"] == "company")].copy()
    c["complete"] = pd.to_datetime(c["period_end"]).dt.date <= cutoff
    rows = [
        "| Ticker | Quarters | Population reviews | Scored | Product reviews | Eligible quarters | Insufficient data | Negative swings | Primary-window eligible (of 8) |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for t, g in c.groupby("ticker"):
        g = g.sort_values("q_index")
        comp = g[g["complete"]]
        last8 = comp.tail(8)
        rows.append(
            f"| {t} | {len(comp)} | {int(g['n_population'].sum()):,} | {int(g['n_records'].sum()):,} | "
            f"{int(g['n_product_reviews'].sum()):,} | {int(comp['eligible'].sum())} | "
            f"{int((comp['signal_status'] == 'insufficient_data').sum())} | {int((comp['signal_status'] == 'negative_swing').sum())} | "
            f"{int(last8['eligible'].sum())} |"
        )
    return rows


def write_report() -> str:
    from reviewtone.pipeline import get_cutoff

    cutoff = get_cutoff()
    q = pd.read_csv(PATHS.processed / "quarterly_tone.csv", low_memory=False)
    val = (
        (PATHS.outputs / "scorer_validation.md").read_text()
        if (PATHS.outputs / "scorer_validation.md").exists()
        else ""
    )
    ev_path, tr_path = PATHS.processed / "evaluation.csv", PATHS.outputs / "test_results.json"
    have_outcomes = ev_path.exists() and tr_path.exists()
    L = [
        "# Does Amazon review tone lead company fundamentals?",
        "",
        f"_Generated {datetime.now(UTC):%Y-%m-%d %H:%M UTC}. Research only — not investment advice._",
        "",
        "## Question",
        "",
        "A short-form video claimed that a sudden negative swing in the tone of a company's Amazon reviews "
        '"will almost always precede a drop in sales". Jin (2023, *JBFA* 50(9–10)) finds a real but modest association '
        "between aggregate review tone and next-quarter sales, earnings surprises and abnormal returns. This project tests "
        "the video's rule as a pre-registered hypothesis (PREREGISTRATION.md, tag `prereg-v1`) on a frozen basket of 12 "
        "consumer companies.",
        "",
        "## Verdict",
        "",
    ]
    if have_outcomes:
        tr = json.loads(tr_path.read_text())
        v = tr["verdict"]
        L += [
            f"**{v['statement']}**",
            "",
            "Pre-registered checks (primary window, Outcome A, LLM tone): "
            + "; ".join(f"{k}: {'pass' if ok else 'fail'}" for k, ok in v["checks"].items())
            + ".",
            "",
            "Full tables: [backtest_summary.md](backtest_summary.md).",
        ]
    else:
        L += [
            "**Pending.** The outcome side (SEC revenue, earnings dates, prices) has not been pulled because "
            "`SEC_USER_AGENT` is not configured (SEC requires a real contact in the User-Agent). Everything up to "
            "the tone signal is complete and frozen; the evaluation runs unchanged with `rt outcomes && rt evaluate` "
            "once it is set. No outcome data has been seen, so the pre-registration is still blind."
        ]
    L += [
        "",
        "## Data coverage",
        "",
        f"McAuley Lab Amazon Reviews 2023, 14 category files; 7.2M basket reviews after brand mapping and dedupe; "
        f"coverage cutoff **{cutoff}** (pre-registered rule). Up to 200 reviews per company-quarter scored "
        "(hash-ranked sample). Quarters with < 30 product reviews in the quarter or any of the prior four are "
        "**insufficient data** and never count as hits or misses.",
        "",
        *_coverage_table(q, cutoff),
        "",
        "Product/listing coverage and what was left out: [catalog_gaps.md](catalog_gaps.md).",
        "",
        "## Method",
        "",
        "1. Brands → Amazon store names (exact match + split-brand rules), 90k listings; families collapse re-listings.",
        "2. Reviews deduplicated across child/duplicate listings; brand ownership windows applied.",
        "3. Tone scored −2…+2 by Claude Haiku 5.5 (Claude Code CLI) with rubric `prompts/tone_v1.md`; star rating hidden "
        "from the scorer; seller/shipping-only reviews excluded from tone.",
        "4. Company tone per fiscal quarter (company's own calendar, verified against filings); baseline = mean of the prior "
        "4 quarterly means; negative swing ⇔ Δ ≤ −0.25.",
        "5. Outcomes: SEC XBRL revenue (point-in-time, Q4 derived), 8-K Item 2.02 dates, market-model CARs. Tests: 2×2 "
        "Fisher vs base rate, Wilson CI, Spearman, FE OLS with wild-cluster bootstrap, within-company permutation, "
        "t+2 placebo, and the same pipeline on stars-only and VADER.",
        "",
        "## Scorer validation",
        "",
        val.replace("# Scorer validation", "").strip(),
        "",
    ]
    if have_outcomes:
        ev = pd.read_csv(ev_path)
        m = ev[
            (ev["status"] == "miss")
            & (ev["measure"] == "llm")
            & (ev["in_primary_eval"] | ev["in_secondary"])
        ]
        L += [
            "## Every miss (LLM tone; full list for all measures in misses.csv)",
            "",
            "| Ticker | Quarter | Δ | n | YoY t | YoY t+1 | window |",
            "|---|---|---:|---:|---:|---:|---|",
        ]
        for _, r in m.sort_values(["ticker", "q_index"]).iterrows():
            w = "primary" if r["in_primary_eval"] else "secondary"
            L.append(
                f"| {r['ticker']} | {r['quarter_label']} | {r['delta']:.3f} | {int(r['n_product_reviews'])} | "
                f"{100 * r['yoy_t']:.1f}% | {100 * r['yoy_t1']:.1f}% | {w} |"
            )
        if m.empty:
            L.append("| — | no misses | | | | | |")
        L.append("")
    L += [
        "## Limitations",
        "",
        "See [limitations.md](limitations.md). The most important: Amazon is a small share of "
        "sales for the staples and conglomerates; the primary window overlaps COVID; power is low (≤ 12 × 8 "
        "quarters); SharkNinja and Sony lack quarterly SEC revenue for most of the window.",
        "",
        "## What would change the conclusion",
        "",
        "- A hit rate ≥ 10 pp above the base rate with a Wilson CI excluding it, replicated in the secondary window and "
        "absent in the t+2 placebo, *and* beating stars-only — the pre-registered bar.",
        "- Live (post-2023) quarters graded in `live_scorecard.csv` with the same frozen rules; a few years of weekly "
        "runs would roughly double the evaluable sample.",
        "- Restricting to companies where Amazon is a disclosed major channel (exploratory, not pre-registered).",
        "",
        "## Companies",
        "",
        ", ".join(f"{c.ticker} ({c.company})" for c in universe()),
        "",
    ]
    out = PATHS.outputs / "REPORT.md"
    out.write_text("\n".join(L) + "\n")
    return str(out)
