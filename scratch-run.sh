export PYTHONPATH=$PWD/src PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
echo "=== the script's output ==="
M=src/populace_dynamics/open_population/national_start.py
T=tests/open_population/test_national_start.py
black --check -q -l 79 $M $T && echo "black: fine"
ruff check --select E,W,F,I,B,UP --ignore E501 $M $T | tail -30
timeout 400 python -m pytest -q --tb=short -rfs $T 2>&1 | tail -5 | cut -c1-300
