export PYTHONPATH=$PWD/src PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
echo "=== the script's output ==="
MODULE=src/populace_dynamics/harness/career_change_score.py
TESTS=tests/harness/test_career_change_score.py
python --version; sha256sum $MODULE $TESTS
echo "--- black"; black --check -l 79 $MODULE $TESTS; echo "black exit $?"
echo "--- ruff"; ruff check --select E,W,F,I,B,UP --ignore E501 $MODULE $TESTS; echo "ruff exit $?"
echo "--- the piece's tests"; python -m pytest -q $TESTS 2>&1 | tail -4; echo "exit ${PIPESTATUS[0]}"
echo "--- called modules"; python -m pytest -q tests/harness/test_moments.py tests/harness/test_epuf_cells.py 2>&1 | tail -3; echo "exit ${PIPESTATUS[0]}"
echo "--- the checker's tests, 500 drawn pairs of sets"; DRAWS=500 python -m pytest -q --tb=short --durations=2 mine/test_own.py 2>&1 | tail -20; echo "exit ${PIPESTATUS[0]}"
echo "--- the checker's faults"; python mine/faults.py; echo "faults exit $?"
echo "--- the builder's 18 faults"; python mine/faults_one.py | grep -E "CAUGHT|MISSED|after|faults missed"; echo "exit ${PIPESTATUS[0]}"
sha256sum $MODULE $TESTS
echo "--- tests that read the whole tree"; timeout 420 bash mine/scans.sh; echo "scans exit $?"
