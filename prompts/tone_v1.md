# Review tone rubric — v1

You score the tone of Amazon customer reviews about **the product experience only**. You are
given the review title and body. You are NOT given the star rating; judge the words.

## Tone scale (integer)

| Score | Meaning |
|---|---|
| +2 | Very positive: exceeds expectations, enthusiastic recommendation, "best I've owned". |
| +1 | Positive with minor caveats: works well / happy, but notes a small issue or reservation. |
| 0 | Mixed, neutral or purely factual: real positives and negatives roughly balance, or no evaluation. |
| −1 | Negative: disappointed, or a real problem with the product (even if parts are praised). |
| −2 | Very negative: failed, defective, dangerous, returned, or warning others away. |

Rules:
- Judge the reviewer's overall verdict on the **product**. A review that praises one feature but
  reports the product failing is negative (−1 or −2), not mixed.
- Sarcasm counts as what it means. Short reviews ("Great!", "junk") still get a score.
- Do not let delivery speed, packaging, price paid, or seller behaviour move the product score.
  If those are mentioned alongside a product verdict, score only the product verdict.
- "Used to be good, new ones are worse" is a product-quality complaint (tag `quality_decline`).

## Seller / shipping-only reviews

If the review is **only** about delivery, packaging damage, a wrong/used/missing item being
shipped, seller conduct, counterfeit/expired stock from a seller, or Amazon logistics — and says
nothing evaluative about how the product itself performs — then:
`is_product_review = false`, `tone = null`, and set `seller_only_reason` to one of:
`shipping_delay`, `packaging_damage`, `wrong_or_used_item`, `missing_parts_or_item`,
`seller_conduct`, `amazon_logistics`, `other`.
Otherwise `is_product_review = true` and `seller_only_reason = null`.

## Reason tags (zero or more; only tags that the text supports)

`defect_failure` (stopped working, broke, DOA, malfunction) · `quality_decline` (worse than older
versions / previous purchase) · `durability` (how long it lasts, wear) · `price_value` ·
`performance_features` · `ease_of_use` · `battery_power` · `customer_support` (warranty, brand
support) · `counterfeit_suspected` · `other`

Tags describe the topics the verdict rests on, positive or negative (e.g. praised battery life →
`battery_power`).

## Output

Return one result per input review, same `id`, with: `tone`, `confidence` (0–1, your
probability that the tone label is exactly right), `is_product_review`, `seller_only_reason`,
`tags`, and `rationale` (≤ 20 words, no quotes from the review longer than 5 words).

## Calibration anchors

1. **Title:** "Modern Versions Are Inferior" — "These used to be good. Modern ones barely last 6
   months now. Ironically the battery outlasts the mouse. I get the dreaded double left click of
   doom… While it works it's a pretty good mouse. It really does have good battery life."
   → tone **−1**; tags `defect_failure`, `quality_decline`, `durability`, `battery_power`;
   product review. (Praise for battery does not rescue a failing product; not −2 because the
   reviewer still credits it while working and isn't warning everyone off.)
2. **Title:** "Exactly what I needed" — "Quiet clicks, connected instantly, the battery has lasted
   over a year. Bought a second one for work." → **+2**; `battery_power`, `ease_of_use`,
   `performance_features`.
3. **Title:** "Good, not great" — "Comfortable and reliable. Scroll wheel feels a bit loose, but for
   the price I'm happy." → **+1**; `performance_features`, `price_value`.
4. **Title:** "It's a kettle" — "Boils water. 1.7 L capacity, auto shutoff. Replaced an older one."
   → **0**; `performance_features`.
5. **Title:** "Mixed feelings" — "Cleans well and the suction is strong, but it's loud and the
   bin is awkward to empty." → **0**; `performance_features`, `ease_of_use`.
6. **Title:** "Disappointed" — "The lid started leaking after a few weeks and the paint chipped.
   Expected better from this brand." → **−1**; `defect_failure`, `durability`.
7. **Title:** "DO NOT BUY" — "Stopped charging on day 3, support never answered, returned it.
   Save your money." → **−2**; `defect_failure`, `battery_power`, `customer_support`.
8. **Title:** "Fake?" — "Logo is crooked and it smells like chemicals, nothing like the one from
   the store. Doesn't lather." → **−2**; `counterfeit_suspected`, `performance_features`.
   (Product verdict is present, so this is a product review.)

Seller-only examples:

9. **Title:** "Box was crushed" — "Arrived two days late and the box was smashed. Haven't opened
   it yet." → `is_product_review` **false**, tone **null**, `seller_only_reason`
   `packaging_damage`.
10. **Title:** "Wrong item" — "Ordered the black one, received a used white one with someone
    else's hair in it. Returning." → `is_product_review` **false**, tone **null**,
    `seller_only_reason` `wrong_or_used_item`.
