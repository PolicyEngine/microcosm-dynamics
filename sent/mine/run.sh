set -u
HERE=src/populace_dynamics/mortality_ses
NEW="$HERE/earnings_groups.py $HERE/earnings_model.py $HERE/earnings_ratios.py"
python -m black --version
python -m black --check $NEW tests/mortality_ses; echo "black: $?"
python -m black --diff -q $NEW tests/mortality_ses | head -40
python -m ruff check $NEW tests/mortality_ses; echo "ruff: $?"
sha256sum $NEW tests/mortality_ses/*
echo "the new tests on the programs as they were:"
mkdir keep; cp $HERE/earnings_ratios.py $HERE/earnings_groups.py keep/
cp mine/old/earnings_ratios.py mine/old/earnings_groups.py $HERE/
python -m pytest tests/mortality_ses -q -p no:warnings -p no:cacheprovider \
  --tb=no -rfE 2>&1 | grep -aE "^FAILED|^ERROR|passed|failed" \
  | cut -c1-170
cp keep/earnings_ratios.py keep/earnings_groups.py $HERE/
echo "the new tests on the new programs:"
python -m pytest tests/mortality_ses -q -p no:warnings -p no:cacheprovider \
  --tb=short 2>&1 | tail -60
date -u; timeout 420 python mine/second.py 2000 400; echo "second: $?"
date -u; python mine/faults.py; date -u
sha256sum $NEW
