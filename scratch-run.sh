export PYTHONPATH=$PWD/src PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
echo "=== the script's output ==="
MODULE=src/populace_dynamics/harness/career_change_score.py
TESTS=tests/harness/test_career_change_score.py
python --version
python -c "import numpy, pandas; print('numpy', numpy.__version__, 'pandas', pandas.__version__)"
black --version
echo "--- black"; black --check --diff -l 79 $MODULE $TESTS; echo "black exit $?"
echo "--- ruff"; ruff check --select E,W,F,I,B,UP --ignore E501 $MODULE $TESTS; echo "ruff exit $?"
echo "--- new tests"; python -m pytest -q --durations=3 $TESTS; echo "new tests exit $?"
echo "--- tests of the called modules"; python -m pytest -q tests/harness/test_moments.py tests/harness/test_epuf_cells.py; echo "called modules exit $?"
echo "--- faults"; python mine/faults.py; echo "faults exit $?"
