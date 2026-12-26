set -uo pipefail
F="src/populace_dynamics/data/family_accuracy.py tests/data/test_family_accuracy.py"
ruff check $F; echo "ruff: $?"
black --check $F; echo "black: $?"
python -m pytest -q -p no:cacheprovider --tb=short -rs tests/data/test_family_accuracy.py; echo "tests: $?"
