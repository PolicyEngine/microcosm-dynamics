export PYTHONPATH=$PWD/src PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
echo "=== the script's output ==="
NEW=src/populace_dynamics/benefit_totals.py
TESTS=tests/test_benefit_totals.py
echo "== 1. the tests without the module"
mv $NEW mine/held.py
python -m pytest -q -p no:cacheprovider --tb=line $TESTS 2>&1 | tail -4
mv mine/held.py $NEW
echo "== 2. the tests with it"
python -m pytest -q -p no:cacheprovider --tb=short --durations=5 $TESTS 2>&1 | tail -150 | cut -c1-220
echo "== 3. Black and Ruff"
black --check -l 79 $NEW $TESTS; echo "black $?"
ruff check --select E,W,F,I,B,UP --ignore E501 $NEW $TESTS; echo "ruff $?"
echo "== 4. the faults"
timeout 400 python mine/faults.py 2>&1 | cut -c1-300; echo "faults ${PIPESTATUS[0]}"
echo "== done"
