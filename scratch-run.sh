export PYTHONPATH=$PWD/src PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
echo "=== the script's output ==="
M=src/populace_dynamics/open_population/joint_run.py
T=tests/open_population/test_joint_run.py
black -q --diff -l 79 $M $T | head -120
black --check -q -l 79 $M $T && echo "black: fine"
ruff check --select E,W,F,I,B,UP --ignore E501 $M $T | tail -30
echo "=== new tests, new module"
timeout 400 python -m pytest -q --tb=short -rfs --durations=3 $T 2>&1 | tail -50 | cut -c1-300
echo "=== new tests, old module"
cp $M /tmp/new_module.py
cp mine/old_module.py $M
timeout 400 python -m pytest -q --tb=no -rf $T 2>&1 | grep -E "^FAILED|passed" | sed 's/.*:://' | cut -c1-190
cp /tmp/new_module.py $M
echo "=== planted faults"
timeout 500 python mine/faults.py
echo "=== the package's own test files"
timeout 600 python -m pytest -q --tb=short tests/open_population tests/test_entrant_schedule.py tests/test_entrant_id_allocation.py 2>&1 | tail -3
