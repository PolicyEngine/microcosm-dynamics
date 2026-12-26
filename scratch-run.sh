set -uo pipefail
python scripts/track_b_exposure_inventory.py > ../list.log 2>&1; echo "list written: $?"
python scripts/count_test_tiers.py > ../count.log 2>&1; echo "count written: $?"
git diff --numstat -- docs/design/track_b_b0_2_exposure_inventory.json tests/tier_counts.json
git diff -U0 -- tests/tier_counts.json | grep '^[+-]' | cut -c1-200
F="scripts/track_b_exposure_inventory.py src/populace_dynamics/data/psid_yearly_labor_income.py src/populace_dynamics/data/psid_yearly_labor_income_registry.py tests/income_resources/test_psid_yearly_labor_income.py tests/income_resources/test_psid_yearly_labor_income_table.py tests/income_resources/test_psid_yearly_labor_income_properties.py tests/income_resources/test_psid_yearly_labor_income_metadata.py"
git add -A; git -c user.name=x -c user.email=x@example.com commit -q -m 'With the list and the count'
python scripts/track_b_exposure_inventory.py --check > ../check.log 2>&1; echo "check: $?"
ruff check $F; echo "ruff: $?"
black --check $F; echo "black: $?"
python -m pytest -q -p no:cacheprovider --tb=short tests/income_resources/test_psid_yearly_labor_income.py tests/income_resources/test_psid_yearly_labor_income_table.py tests/income_resources/test_psid_yearly_labor_income_properties.py tests/income_resources/test_psid_yearly_labor_income_metadata.py tests/test_track_b_exposure_inventory.py; echo "tests: $?"
