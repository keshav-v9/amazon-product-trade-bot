# Pre-registration: Amazon review tone → company fundamentals

**Frozen at git tag `prereg-v1`, before any revenue, earnings-date or price data was pulled.**
Nothing above the "Amendments" heading may change after that tag (the code enforces this:
`reviewtone.outcomes.sec.require_prereg` refuses to fetch outcome data otherwise). Any later
change goes in a dated amendment, and every result that depends on it is labelled exploratory.

## 1. Hypothesis

H1 (the video's claim, tested as stated): a sudden negative swing in the aggregate tone of a
company's Amazon US product reviews in fiscal quarter *t* is followed by revenue deceleration in
quarter *t+1*.
H0: negative swings are followed by deceleration no more often than all eligible quarters are.

Background: Jin (2023), *Journal of Business Finance & Accounting* 50(9–10), 1910–1942, finds that
aggregate review tone is associated with upcoming quarterly sales, earnings surprises and abnormal
returns, with negative tone more informative, after controlling for star rating, volume and
dispersion. A null result here is a valid, reportable outcome.

## 2. Universe (frozen)

Twelve companies, taken from the video's list: LOGI, SN, HELE, HBB, NWL, SPB, SONY, PG, CL, CHD,
CLX, YETI. The brand → Amazon store mapping is in `config/universe.yaml` at this tag. No company
is added, dropped or reweighted after outcomes are seen. A company's outcome is "unavailable"
only under the generic data-availability rules in §5. Those rules are applied mechanically and
logged in DECISIONS.md before evaluation.

## 3. Data and tone measures

- **Reviews:** McAuley Lab Amazon Reviews 2023 (snapshot downloaded 2026-11-27), 14 category
  files. Listings are matched to brands by exact store name plus the brand rules in
  universe.yaml. Brand ownership windows (`since`/`until`) apply. Reviews are deduplicated by
  user + timestamp + text.
- **Coverage cutoff (rule):** the last calendar month whose basket-wide review count is ≥ 50% of
  the median of the preceding 24 months. Applied to the extracted data, this gives **2023-04-30**.
  Only fiscal quarters ending on or before the cutoff are complete.
- **Sampling:** in each company × fiscal quarter, the 200 reviews with the smallest
  sha256("20261127|review_id") are scored, or all reviews if there are fewer than 200.
- **Text tone (primary measure, `llm`):** the rubric `prompts/tone_v1.md` (−2…+2; seller- or
  shipping-only reviews are excluded). Its SHA-256 hash is stored with every score. The star
  rating is not shown to the scorer.
- **Scorer choice (rule):** among candidate models (Claude Haiku 5.5 and Sonnet 5.5 via the
  Claude Code CLI), use Haiku for bulk scoring unless Sonnet's quadratic-weighted kappa against
  the gold set (200 Logitech reviews labelled by Claude Opus 5.5) is more than 0.05 higher. If
  neither reaches QWK ≥ 0.60, report the scorer as unreliable and evaluate it anyway, labelled.
  This choice uses gold-set metrics only.
- **Baselines (same sampled product reviews):** `stars` = rating − 3; `vader` = 2 × VADER compound.
- **Company aggregation:** all sampled product reviews are pooled equally (primary).
  Equal weighting across product families is a robustness check.

## 4. Signal

- Signal date: the first trading day after fiscal quarter *t* ends.
- baseline_t = equal-weighted mean of the four prior quarterly means (t−1…t−4,
  calendar-adjacent). delta_t = mean_tone_t − baseline_t.
- **Negative swing:** delta_t ≤ −θ with **θ = 0.25**, fixed. No tuning.
- **Eligible:** n_product_reviews ≥ **min_n = 30** in t and in each of t−1…t−4, and t is complete.
  Ineligible quarters are "insufficient data". They are never hits or misses.

## 5. Outcomes

- Revenue comes from SEC XBRL company facts. Concept priority:
  RevenueFromContractWithCustomerExcludingAssessedTax → Revenues → SalesRevenueNet →
  RevenueFromContractWithCustomerIncludingAssessedTax (→ ifrs-full Revenue).
  - Q1–Q3 use 3-month facts. Q4 = annual − (Q1 + Q2 + Q3), flagged `derived`.
  - Values are point-in-time: the first-filed value is kept, with its filing date.
  - YoY growth = rev_t / rev_{t−4} − 1.
  - Data-availability rule: an outcome is unavailable if a needed quarterly value doesn't exist
    in XBRL. This is expected for SharkNinja (first SEC filing 2023) and Sony (20-F filer)
    before 2023. Unavailable quarters are reported as such, not dropped silently.
- **Outcome A (primary):** deceleration ⇔ yoy(t+1) < yoy(t). Hit = negative swing followed by
  deceleration. Miss = negative swing with no deceleration. Deceleration without a signal is a
  false negative. Continuous version: yoy(t+1) − yoy(t).
- **Outcome B (secondary):** yoy(t) − mean(yoy(t−1…t−4)). Quarter t's revenue is reported after
  the signal date.
- **Outcome C (secondary):** CAR[−1,+1] around quarter t's earnings announcement (8-K Item 2.02;
  for 20-F filers, a 6-K results filing). Day 0 moves to the next trading day if the filing is
  accepted at or after 16:00 ET. Also drift from the signal date to day 0 + 1.
  - Abnormal returns use a market model against SPY. Beta is estimated over the 250 trading days
    before the signal date and skipped if fewer than 120 are available.
- **No look-ahead:** every outcome's public date (filing or acceptance date) must be after the
  signal date. This is asserted per row.

## 6. Windows

- **Primary:** per company, the 12 most recent complete fiscal quarters ending on or before the
  cutoff. The first 4 are warm-up only; the **last 8 are the held-out evaluation quarters**.
  The window overlaps the COVID demand shock.
- **Secondary:** all eligible quarters ending between 2017-01-01 and the cutoff.
- **Live:** Apify data, used for forward monitoring only and graded separately in
  live_scorecard.csv.

## 7. Tests

Run for each window and each tone measure (llm, stars, vader):

1. 2×2 table (swing × deceleration), with a one-sided Fisher exact test (greater). The base rate
   is the share of all eligible quarters that decelerate.
2. Hit rate with a 95% Wilson CI.
3. Spearman ρ between delta and each outcome (A continuous, B, CAR, drift).
4. Pooled OLS: A_change ~ delta + Δmean_stars + log(n) + company fixed effects, with cluster-robust
   t. The p-value comes from a restricted wild-cluster bootstrap with Rademacher weights (full
   enumeration when 2^G ≤ 9,999).
5. Permutation test: delta is shuffled within company 10,000 times; the statistic is pooled
   Spearman ρ(delta, A_change).
6. Placebo: delta_{t+2} in place of delta_t, which should show no effect.

**Multiple comparisons:** A is primary. B and C are secondary (Holm-adjusted across the two).
Everything else is exploratory.

## 8. Success criterion

The claim is supported only if **all** of the following hold in the primary window for the `llm`
measure:

- hit rate − base rate ≥ 10 percentage points;
- the Wilson 95% lower bound is above the base rate;
- Fisher p < 0.05;
- the `llm` hit rate is above the `stars` hit rate;
- the OLS delta coefficient is > 0 with wild-cluster bootstrap p < 0.05.

Otherwise the report states: **"no reliable evidence."**

Power is low (at most 12 companies × 8 quarters, and some outcomes unavailable), and the report
says so.

## 9. Outputs

evaluation.csv (one row per measure × company × quarter), misses.csv (every miss, for every
measure and window), outputs/backtest_summary.md and outputs/REPORT.md. Research only — not
investment advice.

## Amendments

(none)
