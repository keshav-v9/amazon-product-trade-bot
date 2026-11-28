# Catalog gaps

What could not be found or mapped, and roughly how large each gap is. Sizes use the McAuley
metadata `rating_number` (lifetime rating count at crawl time, 2023) as the volume proxy.

## Discovery source

- **Only the McAuley Lab Amazon Reviews 2023 item metadata was used for discovery.** The spec also
  lists brand storefronts, Amazon search and an Apify product/search actor. No `APIFY_TOKEN` was
  available for this run, and scraping Amazon directly would breach the project's data-access rules,
  so products launched after the 2023 crawl, or never crawled, are missing. Storefront URLs are
  unverified for the same reason.
- McAuley metadata has no seller-of-record, so `is_official_store` and `seller_of_record` are blank and
  third-party resellers listing under the brand's store name cannot be separated.
- Category files used: Appliances, Baby_Products, Beauty_and_Personal_Care, Cell_Phones_and_Accessories, Electronics, Health_and_Household, Home_and_Kitchen, Office_Products, Patio_Lawn_and_Garden, Pet_Supplies, Sports_and_Outdoors, Tools_and_Home_Improvement, Toys_and_Games, Video_Games.
  Brands that sell mainly in other categories (e.g. Grocery, Automotive, Industrial) are under-covered.

## Coverage by company

| Ticker | Listings | Families | Ratings (all matched) | Priority families | Priority share of ratings | Long-tail families |
|---|---:|---:|---:|---:|---:|---:|
| CHD | 3,138 | 2,023 | 4,170,082 | 50 | 49% | 1,973 |
| CL | 3,881 | 1,865 | 2,407,199 | 50 | 67% | 1,815 |
| CLX | 3,953 | 2,424 | 4,426,792 | 50 | 56% | 2,374 |
| HBB | 2,159 | 1,676 | 1,940,696 | 50 | 61% | 1,626 |
| HELE | 6,820 | 4,065 | 5,910,816 | 50 | 42% | 4,015 |
| LOGI | 3,505 | 1,908 | 4,431,960 | 50 | 60% | 1,858 |
| NWL | 26,134 | 18,050 | 11,874,477 | 50 | 30% | 18,000 |
| PG | 16,251 | 9,164 | 13,730,163 | 50 | 26% | 9,114 |
| SN | 1,602 | 1,285 | 1,607,835 | 50 | 71% | 1,235 |
| SONY | 18,455 | 11,968 | 4,940,565 | 50 | 46% | 11,918 |
| SPB | 4,120 | 3,179 | 3,945,678 | 50 | 41% | 3,129 |
| YETI | 476 | 296 | 756,370 | 22 | 81% | 274 |

Priority set = families ranked by ratings until ≥80% of company volume or 50 families (the spec's
rule). All matched listings, not just the priority set, feed the McAuley backtest (DECISIONS.md D-010).

## Brands with no matched listings

- none

## Listings excluded by split/licensed-brand rules

| Ticker | Brand rule | Reason | Listings | Ratings |
|---|---|---|---:|---:|
| SPB | BLACK+DECKER (licensed appliances) | brand_rule | 2,324 | 1,639,274 |
| HELE | Revlon (licensed hair appliances) | brand_rule | 3,167 | 1,479,049 |
| HELE | Braun (licensed health) | brand_rule | 1,275 | 1,366,417 |
| HELE | Honeywell (licensed home environment) | brand_rule | 2,947 | 492,357 |
| PG | Braun (shaving & grooming) | brand_rule | 693 | 335,765 |
| HELE | Vicks (licensed devices) | brand_rule | 299 | 289,275 |
| PG | Vicks (OTC) | brand_rule | 111 | 268,905 |
| SPB | Remington (personal care) | brand_rule | 373 | 38,060 |
| SPB | Hot Shot | brand_rule | 60 | 7,143 |
| HELE | Braun (licensed health) | ambiguous_company | 1 | 359 |
| PG | Braun (shaving & grooming) | ambiguous_company | 1 | 359 |

Rejected listings under a shared store name belong to the other owner of that brand name
(e.g. Revlon cosmetics → Revlon, Inc.; Braun kitchen → De'Longhi; Honeywell thermostats → Resideo;
BLACK+DECKER tools → Stanley Black & Decker) or matched no rule for either company.

## Similar store names deliberately NOT mapped (ambiguous / different company)

Top 40 by rating volume among store names sharing a prefix with a basket brand:

- Blue Buffalo: 683,679 ratings
- Blue Sky: 328,205 ratings
- BLUE PANDA: 215,580 ratings
- Blue Wave: 121,588 ratings
- Blue Summit Supplies: 112,850 ratings
- Burt's Bees Baby: 107,155 ratings
- BLUE LIZARD: 67,284 ratings
- Blue Donuts: 64,250 ratings
- GRACO: 64,195 ratings
- Blue Diamond: 63,464 ratings
- Astro Pneumatic Tool: 63,316 ratings
- Repel Umbrella: 63,133 ratings
- Blue Magic: 59,221 ratings
- Bounty Hunter: 56,589 ratings
- Blue Cross: 54,319 ratings
- Hello Kitty: 50,096 ratings
- HELLO GIFTIFY: 50,071 ratings
- blue page: 47,715 ratings
- Native Union: 44,619 ratings
- Honeywell Home: 44,443 ratings
- Cascade Mountain Tech: 42,637 ratings
- Blue Orange: 42,260 ratings
- Blue Emu: 39,343 ratings
- Blue Q: 39,323 ratings
- Blue's Clues & You!: 36,750 ratings
- Blue Leaves: 32,388 ratings
- Native Pup: 31,558 ratings
- Blue Ribbon: 30,737 ratings
- Native Pet: 29,690 ratings
- BLUE RIVER SAGE: 28,412 ratings
- Blue Key World: 26,743 ratings
- Blue Mountain Arts: 26,233 ratings
- VENUS VISAGE: 25,557 ratings
- Honeywell Ademco: 25,318 ratings
- Blue Orchards: 25,080 ratings
- Blue Nectar: 24,817 ratings
- Coleman Cable: 23,760 ratings
- OXO Tot: 21,917 ratings
- BLUE GINKGO: 21,892 ratings
- Blue Dog Bakery: 21,357 ratings

## Discontinued products

2,256 matched listings carry 'Discontinued by Manufacturer'. They stay in: their reviews
were written while the product was sold.
