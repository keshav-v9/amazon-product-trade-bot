# Limitations

_Research only — not investment advice._ Every item below either weakens the test or limits what
a result can mean. Items marked **[run]** come from things that couldn't be done in this run;
the rest are inherent to the design.

## Access and scope of this run

- **[run] SEC EDGAR access needs a contact User-Agent.** `SEC_USER_AGENT` was not set when the
  pipeline ran. The code (universe verification, XBRL revenue, 8-K Item 2.02 dates) is
  implemented and tested offline, but outcome data, and therefore the pre-registered evaluation,
  runs only after the owner sets it. Until then the backtest verdict is **pending**, not null.
  The CIK, filer-type and FYE values in `config/universe.yaml` are also unverified until
  `rt universe-verify` runs.
- **[run] No Apify data.** No `APIFY_TOKEN`, so there are no live reviews, no scraper-limit tests
  (`data/access_log.csv` is empty), no storefront discovery and no 2023+ reviews. The 12-quarter
  target is met only inside the McAuley window, which ends 2023-04-30.
- **[run] Jev not used** (no TypeSafe or OpenRouter key). Scoring used Claude Haiku 5.5 through the
  Claude Code CLI. The CLI can't set `temperature`; test-retest agreement on 100 reviews is 90%
  identical tone.
- **[run] Storefront URLs unverified**; discovery is McAuley metadata only (see catalog_gaps.md).

## Amazon's share of each company's sales

Exposure differs hugely. For Logitech, YETI, SharkNinja, Hamilton Beach and Helen of Troy,
Amazon is a major channel. For P&G, Colgate, Clorox and Church & Dwight it is a small slice of a
mostly grocery, mass-retail and international business. For Sony, the products reviewed on
Amazon (headphones, TVs, cameras) are a small part of revenue that is dominated by games,
music, pictures and semiconductors. `amazon_exposure_note` in `outputs/universe_verification.csv`
records what each latest 10-K or 20-F discloses, once SEC access runs. Low exposure is a caveat
and a covariate, not an exclusion.

## Gap between reviews and actual sales

Reviews come from a self-selected minority of buyers and lag purchases by weeks. A quarter's
tone partly reflects products bought in the previous quarter. Reviews also cover **US Amazon
only**, while revenue is global.

## Fake and incentivized reviews

Incentivized and fake reviews skew positive and come in waves around launches. McAuley data has
no Vine flag. The `verified_purchase` flag is kept, but the pre-registered analysis does not
filter on it.

## Pooling variants under one listing

Amazon pools reviews across colours, sizes and sometimes different generations under one
listing, and across duplicate listings. We dedupe identical reviews, but we can't attribute a
pooled review to the exact variant bought.

## Product launches and product-mix changes

A new product's launch-quarter reviews (enthusiastic early adopters or teething problems) move
company tone with no change in underlying demand. Brand acquisitions are handled with `since`
dates. Those dates come from public announcements and still need cross-checking against 10-K
text once SEC access runs.

## Price changes

Tone responds to price: discounts lift perceived value, and price rises lower it. We do not
observe prices over time, so a price-driven swing is indistinguishable from a quality-driven one.

## Scraper caps

Not applicable to the McAuley backtest. Any Apify live data would face Amazon's per-listing
display caps, which the access log is designed to measure.

## Crawl gaps in the McAuley dataset

The dataset was crawled user by user, so coverage of any single item is incomplete, and the
final months are thin. The pre-registered rule cuts the data at **2023-04-30**: April 2023 has
29k basket reviews, against 16k in May and 0.5k in September. Earlier quarters may also be
unevenly covered. Population counts per company-quarter are in `quarterly_tone.csv`
(`n_population`).

## Conglomerate dilution

P&G, Sony and Newell sell thousands of products across segments and geographies. Even a real
tone signal for their Amazon-listed products would be diluted in total revenue. Segment-level
revenue is not used in this version.

## Sample size and statistical power

There are at most 12 companies × 8 held-out quarters, minus ineligible quarters and unavailable
outcomes (SharkNinja has no SEC filings before 2023; Sony files 20-F with little quarterly XBRL).
Only large effects are detectable. The primary window (roughly calendar 2020–2023 Q1) also
overlaps the COVID demand shock and its reversal, which moved revenue growth for these companies
far more than review tone could.

## Scorer error

Haiku vs Opus gold labels: QWK 0.957, 81% exact and 100% within ±1. Seller-only recall is 0.67
(8 of 12 seller-only reviews detected); missed ones are scored as product reviews, which adds
noise. The gold labels are themselves model-generated. `outputs/gold_spotcheck.csv` (local
only, because it contains review text) is there for a human check.

## Look-ahead

Signals use review dates within the quarter. In reality, some reviews posted in quarter *t*
would only be visible after the quarter-end signal date if they were crawled late. McAuley
timestamps are posting dates, so this is a small effect.
