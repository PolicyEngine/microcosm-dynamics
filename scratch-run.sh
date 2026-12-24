export PYTHONPATH=$PWD/src PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
echo "=== the script's output ==="
S=src/populace_dynamics/income_resources/rank_ageing.py
T=tests/income_resources/test_rank_ageing.py
python -c "import numpy, pandas, scipy, sys; print(sys.version.split()[0], numpy.__version__, pandas.__version__, scipy.__version__)"
sha256sum $S $T
echo "--- black"; black --check --diff -l 79 $S $T; echo "black exit $?"
echo "--- ruff"; ruff check --select E,W,F,I,B,UP --ignore E501 $S $T; echo "ruff exit $?"
echo "--- tests"; python -W error::FutureWarning -m pytest -q -p no:cacheprovider $T; echo "tests exit $?"
echo "--- own tests"; OWN_DRAWS=600 python -W error::FutureWarning -m pytest -q -p no:cacheprovider mine/test_own.py; echo "own tests exit $?"
echo "--- ties"; python mine/ties.py; echo "ties exit $?"
echo "--- faults, first tests"; python mine/faults.py mine/test_builder.py; echo "faults exit $?"
echo "--- faults, repaired tests"; python mine/faults.py $T; echo "faults exit $?"
sha256sum $S $T
