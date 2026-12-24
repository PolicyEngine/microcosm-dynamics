export PYTHONPATH=$PWD/src PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
echo "=== the script's output ==="
set -u
T=tests/test_older_earnings.py
M=src/populace_dynamics/older_earnings.py
python -V; python -c "import numpy, pandas, scipy, sklearn; print(numpy.__version__, pandas.__version__, scipy.__version__, sklearn.__version__)"
echo "--- without the module"
mv $M /tmp/kept.py; python -m pytest -q --tb=line -p no:cacheprovider $T 2>&1 | tail -4; mv /tmp/kept.py $M
echo "--- the new tests"
python -m pytest -q --tb=short --durations=5 -p no:cacheprovider $T 2>&1 | tail -80
echo "--- the tests of the modules that it calls"
python -m pytest -q --tb=line -p no:cacheprovider tests/test_m6_engine_forward_earnings.py tests/test_m6_engine_correlated_refresh.py tests/test_m6_engine_rank_refresh.py tests/test_m6_earnings_domain.py tests/test_m6_engine_steps.py tests/test_m6_engine_loop.py tests/test_m6_engine_assembly.py 2>&1 | tail -6
echo "--- format"
black --check --diff -l 79 $M $T; echo "black $?"
ruff check --select E,W,F,I,B,UP --ignore E501 $M $T; echo "ruff $?"
echo "--- faults"
python mine/faults.py; echo "faults $?"
