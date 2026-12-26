set -u
CHANGED="src/populace_dynamics/benefit_parameter_path.py src/populace_dynamics/track_b/insured_career.py src/populace_dynamics/track_b/quarter_amounts.py"
TESTS="tests/test_benefit_parameter_path.py tests/test_track_b_insured_career.py tests/test_track_b_quarter_amounts.py"
echo "--- style"; black -q --check -l 79 $CHANGED $TESTS || black -q --diff -l 79 $CHANGED $TESTS | head -60
ruff check --select E,W,F,I,B,UP --ignore E501 $CHANGED $TESTS | tail -15
echo "--- old files"; find old -type f | sort | head
echo "--- new tests on new code"
timeout 600 python -m pytest -q -p no:cacheprovider --durations=5 $TESTS 2>&1 | tail -40
echo "--- new tests on old code"
mkdir -p /tmp/new; for f in $CHANGED; do cp $f /tmp/new/$(basename $f); cp old/$f $f; done
timeout 400 python -m pytest -q -p no:cacheprovider --tb=no $TESTS 2>&1 | grep '^FAILED\|passed\|failed\|rror' | sed 's/ - .*//; s/\[.*//' | sort | uniq -c
for f in $CHANGED; do cp /tmp/new/$(basename $f) $f; done
echo "--- same numbers as before"
mkdir /tmp/before; cp -r src data tests pyproject.toml /tmp/before/; cp -r old/src/. /tmp/before/src/
python mine/numbers_of.py > /tmp/new.json
(cd /tmp/before && PYTHONPATH=/tmp/before/src python $OLDPWD/mine/numbers_of.py > /tmp/old.json) 
python mine/compare.py /tmp/old.json /tmp/new.json
echo "--- faults"
timeout 500 python mine/faults.py
