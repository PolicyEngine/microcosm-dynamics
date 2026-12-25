export PYTHONPATH=$PWD/src PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
echo "=== the script's output ==="
M=src/populace_dynamics/track_b/ret_years.py
T=tests/test_track_b_ret_years.py
echo "--- style"
black --check -l 79 $M $T; black --diff -q -l 79 $M $T | head -60
ruff check --select E,W,F,I,B,UP --ignore E501 $M $T
echo "--- new tests on the old module"
cp $M mine/new.py; cp mine/old_ret_years.py $M
timeout 200 python -m pytest -q -p no:cacheprovider $T 2>&1 | grep -E "^(E  |FAILED|ERROR|[0-9]+ )" | cut -c1-170 | head -60
cp mine/new.py $M
echo "--- new tests on the new module"
time timeout 200 python -m pytest -q -p no:cacheprovider $T 2>&1 | tail -30 | cut -c1-200
echo "--- planted faults"
timeout 600 python mine/plant.py
git status --short | head
echo "--- the modules it calls"
timeout 420 python -m pytest -q -p no:cacheprovider tests/test_track_b_arf.py tests/test_track_b_ret_grace*.py tests/test_track_b_ret_ledger*.py tests/test_track_b_ret_params.py tests/test_track_b_ret_fra_facts.py 2>&1 | tail -8 | cut -c1-200
