export PYTHONPATH=$PWD/src PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
echo "=== the script's output ==="
M=src/populace_dynamics/labor_alignment.py
T=tests/test_labor_alignment.py
echo "## the piece's tests"
python -m pytest -q --tb=short $T 2>&1 | tail -40
echo "## a second reader's own tests"
timeout 400 python -m pytest -q --tb=short --durations=4 -p no:cacheprovider mine/test_own.py 2>&1 | tail -70
echo "## format and lint"
black --check --diff -l 79 $M $T 2>&1 | tail -40; echo "black ${PIPESTATUS[0]}"
ruff check --select E,W,F,I,B,UP --ignore E501 $M $T; echo "ruff $?"
echo "## faults"
timeout 600 python mine/faults.py; echo "faults $?"
echo "## test files of the modules that it calls"
timeout 300 python -m pytest -q --tb=line -p no:warnings tests/open_population/test_alignment.py tests/open_population/test_conventions.py tests/open_population/test_gates.py tests/test_m6_reporting.py tests/test_m6_earnings_domain.py tests/test_m6_engine_steps.py tests/test_m6_engine_forward_earnings.py tests/test_m6_engine_correlated_refresh.py 2>&1 | tail -15
echo "end"
