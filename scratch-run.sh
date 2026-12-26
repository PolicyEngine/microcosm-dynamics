set -uo pipefail
python scripts/count_test_tiers.py; echo "count: $?"
git diff --stat
F="src/populace_dynamics/income_resources/ssi/runner.py src/populace_dynamics/income_resources/ssi/records.py src/populace_dynamics/income_resources/ssi/example_outcomes.py tests/income_resources/test_ssi_refusals.py tests/income_resources/test_ssi_example_outcomes.py tests/income_resources/test_ssi_worked_examples.py"
ruff check $F; echo "ruff: $?"
black --check $F; echo "black: $?"
python scripts/track_b_exposure_inventory.py --check > /tmp/list.txt; echo "list check: $?"; grep -E 'ssi_refusals|ssi/(runner|records|example_outcomes)' /tmp/list.txt | head
python -m pytest -q -p no:cacheprovider --tb=short -rs tests/income_resources/test_ssi_refusals.py tests/income_resources/test_ssi_example_outcomes.py tests/income_resources/test_ssi_worked_examples.py tests/income_resources/test_ssi_runner_unit.py tests/income_resources/test_ssi_contract.py; echo "ssi tests: $?"
python -m pytest -q -p no:cacheprovider --tb=short -rs tests/income_resources/test_ssi_engine.py tests/income_resources/test_ssi_inventory.py tests/income_resources/test_ssi_dataset_engine.py tests/income_resources/test_ssi_parameters_supplements_evidence.py tests/income_resources/test_ssi_parameters.py; echo "other ssi tests: $?"
