set -uo pipefail
python scripts/track_b_exposure_inventory.py; echo "list written: $?"
git diff --stat
python scripts/track_b_exposure_inventory.py --check; echo "check: $?"
F="scripts/track_b_exposure_inventory.py src/populace_dynamics/data/psid_yearly_labor_income.py src/populace_dynamics/data/psid_yearly_labor_income_registry.py tests/income_resources/test_psid_yearly_labor_income.py tests/income_resources/test_psid_yearly_labor_income_metadata.py tests/income_resources/test_psid_yearly_labor_income_properties.py tests/income_resources/test_psid_yearly_labor_income_table.py"
ruff check $F; echo "ruff: $?"
black --check $F; echo "black: $?"
git add -A; git commit -q -m 'With the list'
python -m pytest -q -p no:cacheprovider --tb=short tests/income_resources/test_psid_yearly_labor_income.py tests/income_resources/test_psid_yearly_labor_income_metadata.py tests/income_resources/test_psid_yearly_labor_income_properties.py tests/income_resources/test_psid_yearly_labor_income_table.py tests/test_track_b_exposure_inventory.py; echo "tests: $?"
