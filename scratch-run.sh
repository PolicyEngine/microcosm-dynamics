set -uo pipefail
python -c "from importlib.util import find_spec; import populace_dynamics; print('populace-fit here:', __import__('importlib').util.find_spec('populace') is not None)" 2>&1 | tail -1
python scripts/track_b_exposure_inventory.py > list.log 2>&1; echo "list written: $?"
python scripts/count_test_tiers.py > count.log 2>&1; echo "count written: $?"; tail -2 count.log | cut -c1-200
git diff --stat -- docs/design/track_b_b0_2_exposure_inventory.json tests/tier_counts.json
git diff -U0 -- tests/tier_counts.json | grep '^[+-]' | cut -c1-200
F="scripts/track_b_exposure_inventory.py src/populace_dynamics/data/family_accuracy.py tests/data/test_family_accuracy.py"
rm -f list.log count.log
git add -A; git -c user.name=x -c user.email=x@example.com commit -q -m 'With the list and the count'
python scripts/track_b_exposure_inventory.py --check > check.log 2>&1; echo "check: $?"
ruff check $F; echo "ruff: $?"
black --check $F; echo "black: $?"
python -m pytest -q -p no:cacheprovider --tb=short -rs tests/data/test_family_accuracy.py tests/data/test_family.py tests/test_track_b_exposure_inventory.py; echo "tests: $?"
