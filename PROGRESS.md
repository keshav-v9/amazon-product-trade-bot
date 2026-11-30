# Progress

## Done
- Phase 1: frozen 12-company universe with split-brand rules; fiscal calendars (unit-tested for LOGI, HELE, YETI 52/53-week); `PREREGISTRATION.md` tagged `prereg-v1` before any outcome data.
- Phase 2: products.csv built from McAuley metadata (14 categories, 90k listings); catalog_gaps.md.
- Phase 3A: 7.2M basket reviews extracted and deduplicated; coverage cutoff 2023-04-30 (pre-registered rule).
- Phase 4: gold set of 200 + 60 reviews labelled by Opus. Haiku chosen (QWK 0.957, within ±1 100%, retest 90%). 74,640 sampled reviews scored with 0 failures (list-price equivalent $13.25 on the Claude subscription).
- Phase 5: quarterly_tone at company, family and ASIN level, for llm, stars and vader. Every quarter from 2017 on is eligible; 18 eligible negative swings across the basket.
- Phase 8 (review side): 36 charts, offline dashboard (verified rendering in headless Chrome), REPORT.md, limitations.md.
- Verification: 10 reviews traced raw → normalized → score → quarter (all match); rerun from cache is identical (outputs/verification.md). Tests (unit + offline integration) and ruff are clean.

## Blocked (owner action)
- **SEC_USER_AGENT**: universe verification, revenue, earnings dates, prices and the pre-registered evaluation are all built and tested offline. To run them:
  `rt universe-verify && rt outcomes && rt evaluate && rt dashboard && rt report`
- **APIFY_TOKEN**: no live data; the weekly job skips review fetching without it.

## Not done (needs SEC access)
- Re-deriving 3 revenue numbers by hand from filings, and the Logitech Q4 FY26 press-release cross-check.
