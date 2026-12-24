export PYTHONPATH=$PWD/src PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
echo "=== the script's output ==="
M=src/populace_dynamics/labor_alignment.py
T=tests/test_labor_alignment.py
echo "## tests before the module exists"
mv $M mine/kept.py
python -m pytest -q --tb=line $T 2>&1 | tail -4
mv mine/kept.py $M
echo "## the new tests"
python -m pytest -q --tb=short --durations=8 $T 2>&1 | tail -80
echo "## format and lint"
black --version; ruff --version
black --check --diff -l 79 $M $T; echo "black $?"
ruff check --select E,W,F,I,B,UP --ignore E501 $M $T; echo "ruff $?"
echo "## faults"
timeout 480 python mine/faults.py; echo "faults $?"
echo "## time for many people"
timeout 120 python mine/many.py; echo "many $?"
echo "## test files of the modules that it calls"
timeout 500 python -m pytest -q --tb=line -p no:warnings tests/open_population/test_alignment.py tests/open_population/test_conventions.py tests/open_population/test_gates.py tests/test_m6_reporting.py tests/test_m6_earnings_domain.py tests/test_m6_engine_steps.py tests/test_m6_engine_forward_earnings.py tests/test_m6_engine_correlated_refresh.py 2>&1 | tail -15
echo "end"
