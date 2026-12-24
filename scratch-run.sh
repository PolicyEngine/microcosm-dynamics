export PYTHONPATH=$PWD/src PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
echo "=== the script's output ==="
MODULE=src/populace_dynamics/harness/career_change_score.py
TESTS=tests/harness/test_career_change_score.py
python --version
echo "--- black"; black --check -l 79 $MODULE $TESTS; echo "black exit $?"
echo "--- ruff"; ruff check --select E,W,F,I,B,UP --ignore E501 $MODULE $TESTS; echo "ruff exit $?"
echo "--- the piece's tests"; python -m pytest -q $TESTS 2>&1 | tail -4
echo "--- called modules"; python -m pytest -q tests/harness/test_moments.py tests/harness/test_epuf_cells.py 2>&1 | tail -3
echo "--- the checker's tests, 1000 drawn pairs of sets"; DRAWS=1000 python -m pytest -q --tb=short --durations=2 mine/test_own.py 2>&1 | tail -40
echo "--- faults"; python mine/faults.py; echo "faults exit $?"
echo "--- tests that read the whole tree"; bash mine/scans.sh
