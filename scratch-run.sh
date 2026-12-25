export PYTHONPATH=$PWD/src PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
echo "=== the script's output ==="
P="src/populace_dynamics/labor_alignment.py tests/test_labor_alignment.py"
echo "## Black and Ruff"
black --check --diff -l 79 $P 2>&1 | head -80
ruff check --select E,W,F,I,B,UP --ignore E501 $P 2>&1 | tail -30
python mine/check.py
echo
echo "## the modules that it calls"
python -m pytest -q -p no:cacheprovider tests/test_m6_earnings_domain.py tests/test_m6_reporting.py tests/open_population/test_conventions.py tests/open_population/test_alignment.py tests/test_m6_engine_forward_earnings.py tests/test_m6_engine_correlated_refresh.py 2>&1 | tail -6
