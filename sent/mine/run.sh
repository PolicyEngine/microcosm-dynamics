set -u
HERE=src/populace_dynamics/mortality_ses
NEW="$HERE/earnings_groups.py $HERE/earnings_model.py $HERE/earnings_ratios.py"
python -m black --check $NEW tests/mortality_ses; echo "black: $?"
python -m black --diff -q $NEW tests/mortality_ses | head -40
python -m ruff check $NEW tests/mortality_ses; echo "ruff: $?"
sha256sum $NEW tests/mortality_ses/*
python -m pytest tests/mortality_ses -q -p no:warnings -p no:cacheprovider \
  --tb=short 2>&1 | tail -80
date -u; python mine/faults.py; date -u
