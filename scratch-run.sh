export PYTHONPATH=$PWD/src PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
echo "=== the script's output ==="
M=src/populace_dynamics/open_population/immigrant_families.py
T=tests/open_population/test_immigrant_families.py
black --check -q -l 79 $M $T && echo "black: fine"
ruff check --select E,W,F,I,B,UP --ignore E501 $M $T | tail -30
echo "=== new tests, new module"
timeout 300 python -m pytest -q --tb=short -rf $T 2>&1 | tail -20 | cut -c1-300
echo "=== the package's own test files"
timeout 900 python -m pytest -q --tb=short tests/open_population 2>&1 | tail -4
echo "=== new tests, old module"
cp mine/old_module.py $M
timeout 300 python -m pytest -q --tb=no -rf $T 2>&1 | grep -E "^FAILED|passed" | sed 's/.*:://' | cut -c1-190
