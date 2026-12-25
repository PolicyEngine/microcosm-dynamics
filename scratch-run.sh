export PYTHONPATH=$PWD/src PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
echo "=== the script's output ==="
M=src/populace_dynamics/open_population/immigration_gate_cells.py
T=tests/open_population/test_immigration_gate_cells.py
black --check -q -l 79 $M $T && echo "black: fine"
ruff check --select E,W,F,I,B,UP --ignore E501 $M $T | tail -30
echo "=== new tests alone"
timeout 400 python -m pytest -q --tb=short -rfs $T 2>&1 | tail -6 | cut -c1-300
echo "=== the package's own test files, with the module of the run"
cp mine/immigrant_families.py src/populace_dynamics/open_population/
cp mine/test_immigrant_families.py tests/open_population/
timeout 400 python -m pytest -q --tb=short -rfs $T tests/open_population/test_immigrant_families.py 2>&1 | tail -6 | cut -c1-300
timeout 900 python -m pytest -q --tb=short tests/open_population tests/test_entrant_schedule.py tests/test_entrant_id_allocation.py 2>&1 | tail -4
