set -uo pipefail
python scripts/track_b_exposure_inventory.py --check > /dev/null; echo "data list: $?"
F="src/populace_dynamics/data/psid_yearly_labor_income.py src/populace_dynamics/data/psid_yearly_labor_income_registry.py tests/income_resources/test_psid_yearly_labor_income.py tests/income_resources/test_psid_yearly_labor_income_metadata.py tests/income_resources/test_psid_yearly_labor_income_properties.py tests/income_resources/test_psid_yearly_labor_income_table.py"
ruff check $F; echo "ruff: $?"
black --check $F; echo "black: $?"
python -m pytest -q -p no:cacheprovider --tb=short tests/income_resources/test_psid_yearly_labor_income.py tests/income_resources/test_psid_yearly_labor_income_metadata.py tests/income_resources/test_psid_yearly_labor_income_properties.py tests/income_resources/test_psid_yearly_labor_income_table.py 2>&1 | tail -15; echo "tests: $?"
