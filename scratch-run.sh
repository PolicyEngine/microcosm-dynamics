export PYTHONPATH=$PWD/src PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
echo "=== the script's output ==="
NEW=src/populace_dynamics/earnings_record.py
TESTS=tests/test_earnings_record.py
echo "== 1. the piece's tests and the second tests"
python -m pytest -q -p no:cacheprovider --tb=short $TESTS mine/test_second_check.py 2>&1 | tail -15
echo "== 2. five faults"
timeout 500 python mine/planted.py $TESTS mine/test_second_check.py; echo "missed $?"
git status --short | head
echo "== done"
