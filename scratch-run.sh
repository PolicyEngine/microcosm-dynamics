export PYTHONPATH=$PWD/src PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
echo "=== the script's output ==="
NEW=src/populace_dynamics/earnings_record.py
TESTS=tests/test_earnings_record.py
echo "== 2. the tests with it"
python -m pytest -q -p no:cacheprovider --durations=5 $TESTS 2>&1 | tail -60
echo "== 3. Black and Ruff"
black --check -l 79 $NEW $TESTS; echo "black $?"
ruff check --select E,W,F,I,B,UP --ignore E501 $NEW $TESTS; echo "ruff $?"
echo "== 4. the faults"
timeout 400 python mine/faults.py; echo "faults $?"
echo "== 5. further faults"
timeout 500 python mine/more.py; echo "missed $?"
echo "== 6. the tests of the modules it calls"
timeout 300 python -m pytest -q -p no:cacheprovider --tb=short tests/test_covered_payroll.py tests/test_track_b_ret_ledger.py 2>&1 | tail -4
git status --short | head
echo "== done"
