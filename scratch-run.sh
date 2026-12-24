export PYTHONPATH=$PWD/src PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
echo "=== the script's output ==="
NEW=src/populace_dynamics/benefit_totals.py
TESTS=tests/test_benefit_totals.py
echo "== 1. the tests"
python -m pytest -q -p no:cacheprovider --tb=short --durations=3 $TESTS 2>&1 | tail -60 | cut -c1-220
echo "== 2. Black and Ruff"
black --check -l 79 $NEW $TESTS; echo "black $?"
ruff check --select E,W,F,I,B,UP --ignore E501 $NEW $TESTS; echo "ruff $?"
echo "== 3. the faults"
timeout 480 python mine/faults.py 2>&1 | cut -c1-240; echo "faults ${PIPESTATUS[0]}"
echo "== 4. how long it takes"
timeout 120 python mine/speed.py
echo "== 5. the tests of the modules it calls"
timeout 480 python -m pytest -q -p no:cacheprovider --tb=line tests/test_track_b_gross_benefits*.py tests/ss/test_benefits.py tests/ss/test_aux_benefits.py 2>&1 | tail -1 | cut -c1-260
echo "== done"
