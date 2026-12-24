set -u
NEW="src/populace_dynamics/mortality_ses/earnings_*.py"
python -m black --version; python -m ruff --version; python --version
python -m black --check $NEW tests/mortality_ses; echo "black: $?"
python -m ruff check $NEW tests/mortality_ses; echo "ruff: $?"
sha256sum $NEW tests/mortality_ses/*
python -m pytest tests/mortality_ses -q -p no:warnings -p no:cacheprovider \
  --tb=short --durations=5 2>&1 | tail -150
python mine/faults.py
