# Scorer validation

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
