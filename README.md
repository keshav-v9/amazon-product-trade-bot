# reviewtone

**Does the tone of Amazon product reviews lead company fundamentals?**

`reviewtone` is a research pipeline that tests one question, with the rules written down in advance:
when customers suddenly sound much worse about a company's products on Amazon, do that company's
reported revenue and stock returns weaken in the following quarter?

The study maps more than 90,000 Amazon listings to 12 listed consumer-products companies, scores
review text with an LLM using a versioned rubric, and builds a quarterly "negative tone swing"
signal aligned to each company's own fiscal calendar. That signal is then tested against SEC-reported
revenue and market-adjusted returns.

> **Status:** the review side is complete and frozen. That covers discovery (90k listings),
> 7.2M basket reviews, a validated scorer (QWK 0.957 against gold labels), 74,640 scored reviews,
> and quarterly signals. The pre-registration is tagged `prereg-v1`. The outcome side (SEC revenue,
> earnings dates, prices) and the evaluation are built and tested offline. They run once
> `SEC_USER_AGENT` is set, and until then the verdict is **pending**. See
> [outputs/REPORT.md](outputs/REPORT.md) and [outputs/limitations.md](outputs/limitations.md).
>
> _Research only — not investment advice._

---

## Hypothesis and signal

For each company *c* and fiscal quarter *t*:

| Quantity | Definition |
|---|---|
| `mean_tone_t` | Mean rubric score (−2 … +2) over the reviews sampled in quarter *t* that the LLM classed as **product** reviews |
| `baseline_t` | Equal-weighted mean of the quarterly means for *t−1 … t−4*. It is undefined if any of those quarters is missing |
| `delta_t` | `mean_tone_t − baseline_t` |
| **Negative swing** | `delta_t ≤ −θ`, with **θ = 0.25** |
| Eligible quarter | ≥ 30 product reviews in *t* and in each of the 4 prior quarters, and *t* ends before the dataset's coverage cutoff |

The hypothesis is that negative-swing quarters are followed by weaker fundamentals than other
quarters for the same company.

Each test runs on **three tone measures**, all computed over the *same* sampled reviews, so any
difference between them comes from the measure and not the sample:

- `llm`: the rubric score from the LLM scorer
- `stars`: star rating − 3 (1★ → −2 … 5★ → +2)
- `vader`: 2 × the VADER compound score, which puts it on the same −2 … +2 scale

If the LLM measure adds nothing over star ratings, that is a finding in its own right.

### Guarding against overfitting

All parameters marked `[PREREG]` in [config/settings.yaml](config/settings.yaml) are frozen before any
outcome data is seen. These include θ, minimum review counts, sample sizes, random seeds, evaluation
windows and the coverage-cutoff rule. The SEC client enforces this in code. The outcome endpoints
(XBRL company facts) **refuse to run** unless a `prereg-v1` git tag exists and the frozen section of
the pre-registration is unchanged since that tag.

The company basket in [config/universe.yaml](config/universe.yaml) is frozen in the same way: no
company is added, dropped or reweighted after results are seen.

---

## Company universe

| Ticker | Company | Sector ETF | Fiscal year end | Matched listings | Ratings matched |
|---|---|---|---|---:|---:|
| LOGI | Logitech International | XLY | Mar 31 | 3,505 | 4.43 M |
| SN | SharkNinja | XLY | Dec 31 | 1,602 | 1.61 M |
| HELE | Helen of Troy | XLY | Feb 28 | 6,820 | 5.91 M |
| HBB | Hamilton Beach Brands | XLY | Dec 31 | 2,159 | 1.94 M |
| NWL | Newell Brands | XLY | Dec 31 | 26,134 | 11.87 M |
| SPB | Spectrum Brands | XLP | Sep 30 | 4,120 | 3.95 M |
| SONY | Sony Group | XLY | Mar 31 | 18,455 | 4.94 M |
| PG | Procter & Gamble | XLP | Jun 30 | 16,251 | 13.73 M |
| CL | Colgate-Palmolive | XLP | Dec 31 | 3,881 | 2.41 M |
| CHD | Church & Dwight | XLP | Dec 31 | 3,138 | 4.17 M |
| CLX | Clorox | XLP | Jun 30 | 3,953 | 4.43 M |
| YETI | YETI Holdings | XLY | 52/53-week, near Dec 31 | 476 | 0.76 M |

Full coverage detail, including unmatched brands and excluded listings, is in
[outputs/catalog_gaps.md](outputs/catalog_gaps.md). Per-family volumes are in
[outputs/product_families.csv](outputs/product_families.csv).

### Brand attribution

Many brand names on Amazon are shared by more than one company, or licensed out. Each brand in
`universe.yaml` maps to exact McAuley `store` names. Where a name is shared, the listing is narrowed
with category files and title include/exclude patterns:

- **Braun:** shavers go to P&G, thermometers and humidifiers to Helen of Troy (licensed), and kitchen
  products to neither.
- **BLACK+DECKER:** small appliances go to Spectrum Brands (licensed). Tools and floorcare belong to
  Stanley Black & Decker and are excluded.
- **Vicks:** OTC medicines go to P&G, humidifiers and thermometers to Helen of Troy.
- **Revlon, Honeywell, Remington, Hot Shot:** split the same way.

Acquisitions and divestitures are bounded with `since` / `until` dates, for example the Jarden brands
from April 2016 and Osprey from December 2021. Reviews outside those dates don't count toward the
company.

---

## Pipeline

```
 McAuley Amazon Reviews 2023          SEC EDGAR              Prices
 (item metadata + reviews)            (10-K / 10-Q / 20-F)   (yfinance)
          │                                  │                    │
  ┌───────▼────────┐                         │                    │
  │ 1. products    │  brand → store matching, licensed-brand      │
  │                │  splits, product families, catalog gaps      │
  └───────┬────────┘                         │                    │
  ┌───────▼────────┐                         │                    │
  │ 2. collect     │  DuckDB streams 0.3–8 GB gz files, keeps     │
  │                │  basket ASINs, dedupes shared review pools   │
  └───────┬────────┘                         │                    │
  ┌───────▼────────┐                         │                    │
  │ 3. score       │  seeded sample of 200 per company-quarter,   │
  │                │  LLM rubric → tone, product/seller, tags     │
  └───────┬────────┘                         │                    │
  ┌───────▼────────┐  fiscal-quarter means,  │                    │
  │ 4. aggregate   │  baseline, delta, eligibility (llm/stars/vader)
  └───────┬────────┘                         │                    │
  ┌───────▼──────────────────────────────────▼────────────────────▼──┐
  │ 5. evaluate    revenue surprise + market/sector-adjusted returns │
  │                after swing vs. non-swing quarters; permutation   │
  │                tests and bootstrap CIs                           │
  └──────────────────────────────────────────────────────────────────┘
```

### 1. Product discovery ([products.py](src/reviewtone/products.py))

This step scans McAuley item metadata for every store name in the universe and applies the brand
rules. It groups listings into product families and marks a *priority* set per company: families
ranked by rating volume until they reach 80% of volume, capped at 50. It writes
`data/processed/products.csv`, [outputs/product_families.csv](outputs/product_families.csv) and
[outputs/catalog_gaps.md](outputs/catalog_gaps.md).

### 2. Review collection ([collect/mcauley.py](src/reviewtone/collect/mcauley.py))

DuckDB streams each gzipped JSONL review file and keeps only rows whose `parent_asin` is in the
basket, so no file is ever loaded whole into memory. The dataset has no review ID, so one is derived
as `sha256(user_id | timestamp | title | body)`. The ASIN is left out on purpose: Amazon shares one
review pool across child ASINs and duplicate parent listings, so the same review appears under
several ASINs.

### 3. Tone scoring ([score/](src/reviewtone/score/))

The rubric is in [prompts/tone_v1.md](prompts/tone_v1.md). It defines an integer scale from −2 to +2
for the **product experience only**. The model never sees the star rating. Reviews that are only
about shipping, packaging or the seller are flagged `is_product_review = false` and excluded. Each
score also carries a confidence, reason tags (`defect_failure`, `quality_decline`, `durability`, …)
and a short rationale.

Scorer backends share one interface ([score/base.py](src/reviewtone/score/base.py)):

| Backend | Selector | Notes |
|---|---|---|
| Claude Code CLI | `claude_code` (default) | Runs `claude -p --json-schema` headless in an empty temp dir with no tools, hooks or project settings. The output is checked against the schema, then again by pydantic. Uses your Claude subscription rather than an API key. |
| Claude API | `claude_api` | Uses `ANTHROPIC_API_KEY` |
| Jev (TypeSafe) | `jev` | Interface placeholder. It refuses to run until it has been validated against the live API |

The scorer is chosen on **gold-set metrics only**: 200 reviews stratified by star rating, labeled by
a stronger model, with a 50-review human spot-check. The CLI does not expose `temperature`, so every
score is cached and test-retest agreement is measured on 100 re-scored gold reviews.

### 4. Aggregation ([aggregate.py](src/reviewtone/aggregate.py), [fiscal.py](src/reviewtone/fiscal.py))

Each review is assigned to its company's **fiscal** quarter, not the calendar quarter. Calendars are
generated from each company's rule, either month-end or 52/53-week as YETI uses, and checked against
the period-of-report dates in its filings. A data-driven coverage cutoff drops the incomplete final
months of the dataset.

### 5. Outcomes ([outcomes/sec.py](src/reviewtone/outcomes/sec.py))

The SEC client is rate-limited to 8 requests/second (the SEC's limit is 10) and sends the
`SEC_USER_AGENT` header. It caches each raw response once under `data/raw/sec/{date}/`. Revenue is
read from XBRL company facts, trying several revenue concepts in order. Returns are adjusted with a
250-day market beta against SPY and the company's sector ETF.

---

## Quick start

Requires **Python 3.11+**, about **50 GB** of free disk for the raw review files and, for the default
scorer, the [Claude Code CLI](https://claude.com/claude-code).

```bash
git clone https://github.com/keshav-v9/amazon-product-trade-bot.git
cd amazon-product-trade-bot

python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"

cp .env.example .env        # then set SEC_USER_AGENT="Your Name you@example.com"
```

### Download the data

```bash
scripts/download_mcauley.sh                     # all 14 categories into data/raw/mcauley/<today>/
MCAULEY_CATS="Baby_Products Video_Games" \
  scripts/download_mcauley.sh 2026-11-27        # a subset, or resume a dated snapshot
```

Downloads write to `*.part` and are renamed only when complete, so re-running resumes safely.

### Run the pipeline

```bash
rt products          # Phase 2: listings -> data/processed/products.csv, outputs/catalog_gaps.md
rt collect           # Phase 3: stream-filter 38 GB of reviews (~3 min)
rt sample            # fiscal quarters, coverage cutoff, pre-registered 200/quarter sample
rt validate          # Phase 4: gold set, candidate scorers, bulk-scorer choice
rt score --limit 40  # dry run first, then `rt score` (cached; reruns never pay twice)
rt aggregate         # Phase 5: quarterly_tone.csv
rt universe-verify   # Phase 1 check against SEC filings (needs SEC_USER_AGENT)
rt outcomes          # Phase 6: refuses to run unless prereg-v1 is tagged and unchanged
rt evaluate          # Phase 7: evaluation.csv, misses.csv, backtest_summary.md
rt dashboard && rt report
```

`make pilot` runs the Logitech pilot, `make all` runs every phase, and `make weekly` runs the
append-only weekly update. A local cron example:

```cron
17 6 * * 1  cd ~/amazon-product-trade-bot && .venv/bin/python scripts/weekly_update.py >> runs/cron.log 2>&1
```

The GitHub Actions workflow `.github/workflows/weekly.yml` does the same with repo secrets. It
commits only aggregate outputs, never review text.

### Tests and lint

```bash
pytest
ruff check src tests
```

---

## Configuration

| File | Purpose |
|---|---|
| [config/settings.yaml](config/settings.yaml) | Signal parameters, sampling, scorer choice, budget caps, SEC and price settings. `[PREREG]` values are frozen |
| [config/universe.yaml](config/universe.yaml) | The frozen company basket: CIK, filer type, fiscal calendar, sector ETF, brand → store rules |
| [prompts/tone_v1.md](prompts/tone_v1.md) | The versioned scoring rubric with calibration anchors |
| `.env` | `SEC_USER_AGENT` (required). Optional: `ANTHROPIC_API_KEY`, `APIFY_TOKEN`, `TYPESAFE_API_KEY`, `OPENROUTER_API_KEY` |

Paid runs (API or Apify) stop when they reach `budget.per_run_usd` ($5), with a total cap of $25.
Runs through the Claude Code CLI are billed to your subscription. Their list-price equivalent is
still logged for transparency.

---

## Repository layout

```
config/            settings + frozen company universe
prompts/           versioned tone rubric
scripts/           data download
src/reviewtone/
  config.py        paths, settings, universe loading
  fiscal.py        fiscal calendars (month-end and 52/53-week)
  products.py      brand matching and product families
  collect/         McAuley review extraction
  score/           scorer interface + Claude Code / Claude API / Jev backends
  aggregate.py     quarterly tone, baseline, delta, eligibility
  outcomes/        SEC EDGAR client
  pipeline.py      step functions that chain the above
tests/             fiscal-calendar and aggregation tests
outputs/           committed, non-sensitive results (catalog gaps, product families)
data/              raw + processed data — gitignored, never committed
```

---

## Data and privacy

- **Source:** [McAuley Lab, Amazon Reviews 2023](https://amazon-reviews-2023.github.io/) (Hou et al., 2024).
  Discovery uses the 2023 crawl only, so products launched after it are missing. The dataset has no
  seller of record, so third-party resellers listing under a brand's store name can't be separated.
- **Raw data and review text never leave the machine.** `data/` and any file containing review text
  are gitignored. Only aggregate outputs are committed.
- Amazon is **not** scraped directly. Live or recent reviews would come only through a licensed
  provider (Apify), and that path is optional.

---

## Roadmap

- [x] Frozen company universe with licensed and split brand rules
- [x] Fiscal calendars, including 52/53-week years
- [x] Product discovery and catalog-gap report
- [x] Streaming review extraction and deduplication
- [x] Versioned rubric and Claude Code CLI scorer
- [x] Quarterly aggregation, baseline, delta and eligibility
- [x] Rate-limited, cached SEC client with a pre-registration gate
- [x] `rt` CLI, Makefile, weekly update and GitHub Actions workflow
- [x] `PREREGISTRATION.md` and the `prereg-v1` tag (before any outcome data)
- [x] Gold set, scorer selection, test-retest reliability ([scorer_validation.md](outputs/scorer_validation.md))
- [x] Bulk scoring of 74,640 sampled reviews, plus quarterly signals for all 12 companies
- [x] Evaluation code: 2×2/Fisher, Wilson, Spearman, FE OLS with wild-cluster bootstrap, permutation, placebo
- [x] Charts, offline dashboard ([outputs/dashboard.html](outputs/dashboard.html)), report generator
- [ ] Run outcomes and evaluation: needs `SEC_USER_AGENT` (owner-supplied contact)
- [ ] Live data: needs `APIFY_TOKEN` and a chosen, tested actor

---

## License

MIT (as declared in `pyproject.toml`).
