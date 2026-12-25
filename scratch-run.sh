export PYTHONPATH=$PWD/src PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
echo "=== the script's output ==="
P="src/populace_dynamics/income_resources/rank_ageing.py tests/income_resources/test_rank_ageing.py"
echo "## Black and Ruff"
black --check --diff -l 79 $P 2>&1 | head -80
ruff check --select E,W,F,I,B,UP --ignore E501 $P 2>&1 | tail -30
python mine/check.py
