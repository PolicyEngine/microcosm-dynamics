set -u
CHANGED="src/populace_dynamics/benefit_parameter_path.py src/populace_dynamics/track_b/insured_career.py src/populace_dynamics/track_b/quarter_amounts.py"
TESTS="tests/test_benefit_parameter_path.py tests/test_track_b_insured_career.py tests/test_track_b_quarter_amounts.py"
echo "--- style"; black -q --check -l 79 $CHANGED $TESTS && echo black ok; ruff check --select E,W,F,I,B,UP --ignore E501 $CHANGED $TESTS | tail -5
for t in $TESTS; do timeout 300 python -m pytest -q -p no:cacheprovider --tb=short $t 2>&1 | tail -8; done
echo "--- cases"; timeout 200 python mine/cases.py 2>&1 | tail -60
echo "--- new tests that pass on the old code"
mkdir -p /tmp/new; for f in $CHANGED; do cp $f /tmp/new/$(basename $f); cp old/$f $f; done
timeout 400 python -m pytest -q -p no:cacheprovider --tb=no -rA $TESTS > /tmp/old.txt 2>&1
tail -1 /tmp/old.txt
for f in $CHANGED; do cp /tmp/new/$(basename $f) $f; done
for t in $TESTS; do ls old/$t; grep -o '^def test_[a-z0-9_]*' $t | sort > /tmp/a; grep -o '^def test_[a-z0-9_]*' old/$t | sort > /tmp/b; comm -23 /tmp/a /tmp/b | sed 's/def //' | while read n; do echo "$n: old fails $(grep -c "^FAILED.*::$n\b" /tmp/old.txt), passes $(grep -c "^PASSED.*::$n\b" /tmp/old.txt)"; done; done
echo "--- faults"
timeout 600 python mine/faults.py
