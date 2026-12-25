export PYTHONPATH=$PWD/src PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
echo "=== the script's output ==="
M=src/populace_dynamics/open_population/immigration_gate_cells.py
T=tests/open_population/test_immigration_gate_cells.py
black -q --diff -l 79 $M $T | head -120
black --check -q -l 79 $M $T && echo "black: fine"
ruff check --select E,W,F,I,B,UP --ignore E501 $M $T | tail -30
echo "=== new tests, new module, without the module of the run"
timeout 400 python -m pytest -q --tb=short -rfs $T 2>&1 | tail -40 | cut -c1-300
echo "=== new tests, new module, with the module of the run"
cp mine/immigrant_families.py src/populace_dynamics/open_population/
timeout 400 python -m pytest -q --tb=short -rfs $T 2>&1 | tail -30 | cut -c1-300
echo "=== new tests, old module"
cp $M /tmp/new_module.py
cp mine/old_module.py $M
timeout 400 python -m pytest -q --tb=no -rf $T 2>&1 | grep -E "^FAILED|passed" | sed 's/.*:://' | cut -c1-190
cp /tmp/new_module.py $M
echo "=== planted faults"
timeout 600 python mine/faults.py
echo "=== called modules"
timeout 400 python -m pytest -q --tb=short tests/open_population/test_acs_bridge.py tests/open_population/test_acs_reader.py tests/open_population/test_conventions.py tests/test_entrant_schedule.py tests/test_entrant_id_allocation.py 2>&1 | tail -3
