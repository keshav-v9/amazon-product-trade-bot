#!/usr/bin/env bash
# Download McAuley Lab "Amazon Reviews 2023" category files into an immutable, dated raw cache.
# Usage: scripts/download_mcauley.sh [YYYY-MM-DD]   (defaults to today; reuse a date to resume)
# Files are fetched to *.part and renamed only when complete, so a partial file is never mistaken for data.
set -euo pipefail

BASE="https://mcauleylab.ucsd.edu/public_datasets/data/amazon_2023/raw"
DATE="${1:-$(date +%F)}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
OUT="$ROOT/data/raw/mcauley/$DATE"
mkdir -p "$OUT/meta_categories" "$OUT/review_categories"

CATS=(Electronics Home_and_Kitchen Health_and_Household Beauty_and_Personal_Care
      Sports_and_Outdoors Office_Products Pet_Supplies Cell_Phones_and_Accessories
      Tools_and_Home_Improvement Appliances Toys_and_Games
      Baby_Products Patio_Lawn_and_Garden Video_Games)
# Override with e.g. MCAULEY_CATS="Baby_Products Video_Games"
if [[ -n "${MCAULEY_CATS:-}" ]]; then read -ra CATS <<< "$MCAULEY_CATS"; fi

jobs=()
for c in "${CATS[@]}"; do jobs+=("meta_categories/meta_${c}.jsonl.gz"); done
for c in "${CATS[@]}"; do jobs+=("review_categories/${c}.jsonl.gz"); done

fetch() {
  local rel="$1" out="$2" base="$3"
  local dest="$out/$rel"
  if [[ -f "$dest" ]]; then echo "skip $rel (exists)"; return 0; fi
  echo "start $rel $(date +%T)"
  curl -sS -L --retry 10 --retry-delay 5 --retry-all-errors -C - -o "$dest.part" "$base/$rel"
  mv "$dest.part" "$dest"
  echo "done  $rel $(date +%T) $(stat -f %z "$dest") bytes"
}
export -f fetch

printf '%s\n' "${jobs[@]}" | xargs -P 3 -I{} bash -c 'fetch "$@"' _ {} "$OUT" "$BASE"
echo "ALL DONE $(date +%T)"
