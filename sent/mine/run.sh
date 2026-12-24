set -u
HERE=src/populace_dynamics/mortality_ses
NEW="$HERE/earnings_groups.py $HERE/earnings_model.py $HERE/earnings_ratios.py"
python -m black --check $NEW tests/mortality_ses; echo "black: $?"
python -m ruff check $NEW tests/mortality_ses; echo "ruff: $?"
sha256sum $NEW tests/mortality_ses/*
python -m pytest tests/mortality_ses -q -p no:warnings -p no:cacheprovider \
  --tb=short 2>&1 | tail -80
date -u; python mine/second.py 3000 600; date -u
echo "the same with a slip planted; both kinds have to differ:"
cp $HERE/earnings_ratios.py $HERE/earnings_groups.py mine/
sed -i 's/MAX_AGE if is_last else item.lower\[band + 1\] - 1/MAX_AGE if is_last else upper/' $HERE/earnings_ratios.py
sed -i 's/_INDEXING_AGE = 60/_INDEXING_AGE = 61/' $HERE/earnings_groups.py
python mine/second.py 200 60 | grep -v "^  "
cp mine/earnings_ratios.py mine/earnings_groups.py $HERE/
sha256sum $HERE/earnings_ratios.py $HERE/earnings_groups.py
python mine/faults.py; date -u
