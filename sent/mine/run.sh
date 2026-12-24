set -u
HERE=src/populace_dynamics/mortality_ses
NEW="$HERE/earnings_groups.py $HERE/earnings_model.py $HERE/earnings_ratios.py"
python -m black --check $NEW tests/mortality_ses; echo "black: $?"
python -m black --diff -q $NEW tests/mortality_ses | head -60
echo "the files that stand there already:"
python -m black --check $HERE/model.py $HERE/step.py $HERE/specification.py
python -m ruff check $NEW tests/mortality_ses; echo "ruff: $?"
sha256sum $NEW tests/mortality_ses/*
python -m pytest tests/mortality_ses -q -p no:warnings -p no:cacheprovider \
  --tb=short 2>&1 | tail -80
date -u; python mine/second.py; date -u
python mine/faults.py; date -u
