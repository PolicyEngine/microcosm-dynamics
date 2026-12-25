export PYTHONPATH=$PWD/src PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
echo "=== the script's output ==="
M=src/populace_dynamics/open_population/immigrant_families.py
T=tests/open_population/test_immigrant_families.py
black --version; ruff --version
black -q --diff -l 79 $M $T | head -150
black --check -q -l 79 $M $T && echo "black: fine"
ruff check --select E,W,F,I,B,UP --ignore E501 $M $T | tail -30
echo "=== new tests, new module"
timeout 300 python -m pytest -q --tb=short -rf $T 2>&1 | tail -60 | cut -c1-300
echo "=== new tests, old module"
cp $M /tmp/new_module.py
cp mine/old_module.py $M
timeout 300 python -m pytest -q --tb=no -rf $T 2>&1 | tail -60 | cut -c1-230
cp /tmp/new_module.py $M
echo "=== planted faults"
timeout 400 python mine/faults.py
echo "=== called modules"
timeout 600 python -m pytest -q --tb=short -x tests/open_population/test_acs_bridge.py tests/open_population/test_acs_reader.py tests/open_population/test_conventions.py tests/open_population/test_inflow_controls.py tests/open_population/test_schedule.py tests/open_population/test_live_fertility.py tests/test_entrant_schedule.py tests/test_entrant_id_allocation.py 2>&1 | tail -4
echo "=== new tests, the arrival schedules' repair in place"
cp -R mine/arrivals/src/. src/
timeout 300 python -m pytest -q --tb=short -rf $T 2>&1 | tail -15 | cut -c1-300
