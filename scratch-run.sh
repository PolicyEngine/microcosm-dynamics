export PYTHONPATH=$PWD/src PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
echo "=== the script's output ==="
S=src/populace_dynamics/income_resources/rank_ageing.py
T=tests/income_resources/test_rank_ageing.py
python -c "import numpy, pandas, scipy, sys; print(sys.version.split()[0], numpy.__version__, pandas.__version__, scipy.__version__)"
echo "--- black"; black --version; black --check --diff -l 79 $S $T; echo "black exit $?"
echo "--- ruff"; ruff --version; ruff check --select E,W,F,I,B,UP --ignore E501 $S $T; echo "ruff exit $?"
echo "--- tests"; python -W error::FutureWarning -m pytest -q -p no:cacheprovider --durations=3 $T; echo "tests exit $?"
echo "--- timing"; python mine/timing.py; echo "timing exit $?"
echo "--- faults"; python mine/plant.py; echo "faults exit $?"
