set -uo pipefail
python scripts/count_test_tiers.py; echo "count: $?"
git diff --stat
python scripts/track_b_exposure_inventory.py --check; echo "list check: $?"
F="scripts/first_estimates_birth_evidence.py tests/estimates/test_birth_evidence_artifact.py src/populace_dynamics/income_resources/ssi/example_outcomes.py src/populace_dynamics/income_resources/ssi/worked_examples.py tests/income_resources/test_ssi_example_outcomes.py tests/income_resources/test_ssi_worked_examples.py"
ruff check $F; echo "ruff: $?"
black --check $F; echo "black: $?"
git add -A; git commit -q -m 'With the counts'
python -m pytest -q -p no:cacheprovider --tb=short tests/income_resources/test_ssi_example_outcomes.py tests/income_resources/test_ssi_worked_examples.py; echo "ssi tests: $?"
python -m pytest -q -p no:cacheprovider --tb=line tests/estimates/test_birth_evidence_artifact.py; echo "seal tests: $?"
python -m pytest -q -p no:cacheprovider --tb=short tests/test_tier_policy.py tests/test_track_b_exposure_inventory.py; echo "count and list tests: $?"
