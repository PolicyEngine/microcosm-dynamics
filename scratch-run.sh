export PYTHONPATH=$PWD/src PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
echo "=== the script's output ==="
M=src/populace_dynamics/open_population/own_children.py
T=tests/open_population/test_own_children.py
echo "--- style"
black --check -l 79 $M $T; black --diff -q -l 79 $M $T | head -60
ruff check --select E,W,F,I,B,UP --ignore E501 $M $T
echo "--- new tests on the new module"
time timeout 200 python -m pytest -q -p no:cacheprovider $T 2>&1 | tail -30 | cut -c1-200
timeout 600 python mine/plant.py
echo "--- the modules it calls"
ls tests/open_population | grep -E "acs_bridge|convention|live_fertility|errors"
timeout 420 python -m pytest -q -p no:cacheprovider $(ls tests/open_population/test_*.py | grep -E "acs_bridge|convention|live_fertility|errors") 2>&1 | tail -8 | cut -c1-200
