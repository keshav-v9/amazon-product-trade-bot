# Does Amazon review tone lead company fundamentals?

_Generated 2026-11-30 05:39 UTC. Research only — not investment advice._

## Question

A short-form video claimed that a sudden negative swing in the tone of a company's Amazon reviews "will almost always precede a drop in sales". Jin (2023, *JBFA* 50(9–10)) finds a real but modest association between aggregate review tone and next-quarter sales, earnings surprises and abnormal returns. This project tests the video's rule as a pre-registered hypothesis (PREREGISTRATION.md, tag `prereg-v1`) on a frozen basket of 12 consumer companies.

## Verdict

**Pending.** The outcome side (SEC revenue, earnings dates, prices) has not been pulled because `SEC_USER_AGENT` is not configured (SEC requires a real contact in the User-Agent). Everything up to the tone signal is complete and frozen; the evaluation runs unchanged with `rt outcomes && rt evaluate` once it is set. No outcome data has been seen, so the pre-registration is still blind.

## Data coverage

McAuley Lab Amazon Reviews 2023, 14 category files; 7.2M basket reviews after brand mapping and dedupe; coverage cutoff **2023-04-30** (pre-registered rule). Up to 200 reviews per company-quarter scored (hash-ranked sample). Quarters with < 30 product reviews in the quarter or any of the prior four are **insufficient data** and never count as hits or misses.

| Ticker | Quarters | Population reviews | Scored | Product reviews | Eligible quarters | Insufficient data | Negative swings | Primary-window eligible (of 8) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| CHD | 29 | 269,720 | 6,200 | 5,956 | 25 | 4 | 1 | 8 |
| CL | 29 | 179,324 | 6,200 | 5,960 | 25 | 4 | 3 | 8 |
| CLX | 29 | 334,060 | 6,200 | 5,984 | 25 | 4 | 3 | 8 |
| HBB | 29 | 326,826 | 6,200 | 6,118 | 25 | 4 | 3 | 8 |
| HELE | 29 | 670,995 | 6,240 | 6,169 | 25 | 4 | 1 | 8 |
| LOGI | 29 | 402,568 | 6,200 | 6,114 | 25 | 4 | 2 | 8 |
| NWL | 29 | 1,290,989 | 6,200 | 6,069 | 25 | 4 | 1 | 8 |
| PG | 29 | 858,336 | 6,200 | 5,952 | 25 | 4 | 0 | 8 |
| SN | 29 | 239,864 | 6,200 | 6,121 | 25 | 4 | 2 | 8 |
| SONY | 29 | 428,539 | 6,200 | 5,982 | 25 | 4 | 1 | 8 |
| SPB | 29 | 441,457 | 6,200 | 6,112 | 25 | 4 | 0 | 8 |
| YETI | 30 | 88,087 | 6,400 | 6,193 | 26 | 4 | 1 | 8 |

Product/listing coverage and what was left out: [catalog_gaps.md](catalog_gaps.md).

## Method

1. Brands → Amazon store names (exact match + split-brand rules), 90k listings; families collapse re-listings.
2. Reviews deduplicated across child/duplicate listings; brand ownership windows applied.
3. Tone scored −2…+2 by Claude Haiku 5.5 (Claude Code CLI) with rubric `prompts/tone_v1.md`; star rating hidden from the scorer; seller/shipping-only reviews excluded from tone.
4. Company tone per fiscal quarter (company's own calendar, verified against filings); baseline = mean of the prior 4 quarterly means; negative swing ⇔ Δ ≤ −0.25.
5. Outcomes: SEC XBRL revenue (point-in-time, Q4 derived), 8-K Item 2.02 dates, market-model CARs. Tests: 2×2 Fisher vs base rate, Wilson CI, Spearman, FE OLS with wild-cluster bootstrap, within-company permutation, t+2 placebo, and the same pipeline on stars-only and VADER.

## Scorer validation

Gold set: 200 LOGI reviews (40 per star rating, spread across 25 years), labelled by `claude-opus-5-5` with `prompts/tone_v1.md` (sha256 `ab5312d14cbe…`). Gold: 0 seller-only in the star-stratified set (12 incl. check set), tone distribution -2: 44, -1: 61, +0: 20, +1: 37, +2: 38.

| Scorer | n | exact | within ±1 | QWK | Spearman vs stars | seller-only P | seller-only R |
|---|---:|---:|---:|---:|---:|---:|---:|
| claude_code:claude-haiku-5-5 | 200 | 81.0% | 100.0% | 0.957 | 0.875 | 1.00 | 0.67 |
| claude_code:claude-sonnet-5-5 | 200 | 86.0% | 99.5% | 0.964 | 0.890 | 1.00 | 0.83 |
| stars (rating−3) | 200 | 58.0% | 95.5% | 0.860 | 1.000 | nan | nan |
| vader (2×compound) | 200 | 31.5% | 62.5% | 0.415 | 0.539 | nan | nan |

Test-retest (claude-haiku-5-5, 100 gold reviews scored twice, cache bypassed): identical tone 90.0% of 100 pairs; identical product/seller-only class 100.0%.

**Bulk scorer (pre-registered rule: Haiku unless Sonnet's QWK is > 0.05 higher): `claude-haiku-5-5`.** Chosen on these numbers only; no outcome data had been pulled.

Stars and VADER rows are reference points: stars can't detect seller-only reviews (precision is n/a).

List-price-equivalent CLI cost of validation calls: claude-opus-5-5 $1.41, claude-haiku-5-5 $0.06, claude-sonnet-5-5 $0.61 (billed to the Claude subscription, not API credit).

Seller-only precision/recall are measured on the gold set plus a 60-review check set of reviews mentioning shipping/packaging/sellers (gold labels by the same gold model).

## Limitations

See [limitations.md](limitations.md). The most important: Amazon is a small share of sales for the staples and conglomerates; the primary window overlaps COVID; power is low (≤ 12 × 8 quarters); SharkNinja and Sony lack quarterly SEC revenue for most of the window.

## What would change the conclusion

- A hit rate ≥ 10 pp above the base rate with a Wilson CI excluding it, replicated in the secondary window and absent in the t+2 placebo, *and* beating stars-only — the pre-registered bar.
- Live (post-2023) quarters graded in `live_scorecard.csv` with the same frozen rules; a few years of weekly runs would roughly double the evaluable sample.
- Restricting to companies where Amazon is a disclosed major channel (exploratory, not pre-registered).

## Companies

LOGI (Logitech International S.A.), SN (SharkNinja, Inc.), HELE (Helen of Troy Limited), HBB (Hamilton Beach Brands Holding Company), NWL (Newell Brands Inc.), SPB (Spectrum Brands Holdings, Inc.), SONY (Sony Group Corporation), PG (The Procter & Gamble Company), CL (Colgate-Palmolive Company), CHD (Church & Dwight Co., Inc.), CLX (The Clorox Company), YETI (YETI Holdings, Inc.)

