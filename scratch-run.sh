set -uo pipefail
python scripts/track_b_exposure_inventory.py > ../list.log 2>&1; echo "list written: $?"
python scripts/count_test_tiers.py > ../count.log 2>&1; echo "count written: $?"
git diff --numstat -- docs/design/track_b_b0_2_exposure_inventory.json tests/tier_counts.json
git diff -U0 -- tests/tier_counts.json | grep '^[+-]' | cut -c1-200
git add -A; git -c user.name=x -c user.email=x@example.com commit -q -m 'With the list and the count'
python scripts/track_b_exposure_inventory.py --check > ../check.log 2>&1; echo "check: $?"
