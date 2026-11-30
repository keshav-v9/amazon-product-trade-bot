# Verification

## 10 reviews traced raw → normalized → score → quarter

| review_id | raw file | raw line found | text sha matches | rating | tone (llm) | product? | review date | fiscal quarter |
|---|---|---|---|---:|---:|---|---|---|
| mc_0ea094b1ed3a9e62184392a4 | Pet_Supplies.jsonl.gz | yes | yes | 5.0 | 1.0 | True | 2021-07-25 | CHD FY21 Q3 (= FY21 Q3) |
| mc_16a5c514ee53131940e4101b | Electronics.jsonl.gz | yes | yes | 5.0 | 2.0 | True | 2022-02-22 | SONY FY22 Q4 (= FY22 Q4) |
| mc_0c2b0569b4750b75ff6fa687 | Video_Games.jsonl.gz | yes | yes | 4.0 | 0.0 | True | 2016-08-02 | SONY FY17 Q2 (= FY17 Q2) |
| mc_071289f0c04fd64951e6da29 | Video_Games.jsonl.gz | yes | yes | 3.0 | 1.0 | True | 2020-01-06 | LOGI FY20 Q4 (= FY20 Q4) |
| mc_1a925451e8d6c1f066fa1055 | Patio_Lawn_and_Garden.jsonl.gz | yes | yes | 5.0 | 2.0 | True | 2019-12-28 | SPB FY20 Q1 (= FY20 Q1) |
| mc_9771fb20a96f433a6a858adb | Home_and_Kitchen.jsonl.gz | yes | yes | 3.0 | -1.0 | True | 2018-03-10 | HBB FY18 Q1 (= FY18 Q1) |
| mc_9ecdf43f732720a927dffe9c | Home_and_Kitchen.jsonl.gz | yes | yes | 5.0 | 1.0 | True | 2016-04-29 | HBB FY16 Q2 (= FY16 Q2) |
| mc_c935acfa6f3f1432e78fc1f8 | Health_and_Household.jsonl.gz | yes | yes | 5.0 | 1.0 | True | 2017-05-15 | PG FY17 Q4 (= FY17 Q4) |
| mc_f632731e8aa0dba020404eea | Health_and_Household.jsonl.gz | yes | yes | 5.0 | 2.0 | True | 2023-03-12 | CLX FY23 Q3 (= FY23 Q3) |
| mc_a974367a55304ba488b9e77e | Tools_and_Home_Improvement.jsonl.gz | yes | yes | 5.0 | 2.0 | True | 2019-06-25 | NWL FY19 Q2 (= FY19 Q2) |

## Rerun from cache

Re-aggregated 256,662 quarterly rows from the cached sample + scores: **identical**.

