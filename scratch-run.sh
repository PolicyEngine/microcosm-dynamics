export PYTHONPATH=$PWD/src PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
echo "=== the script's output ==="
set -u
T=tests/open_population/test_population_gate_cells.py
M=src/populace_dynamics/open_population/population_gate_cells.py
echo "--- 1 tests without the module"
mv $M mine/held.py
python -m pytest -q -p no:cacheprovider $T 2>&1 | tail -4
mv mine/held.py $M
echo "--- 2 tests with it"
python -m pytest -q -p no:cacheprovider --durations=6 $T 2>&1 | tail -30
echo "--- 3 format and lint"
black --check -l 79 $M $T; ruff check --select E,W,F,I,B,UP --ignore E501 $M $T; ruff check $M $T; black --check $M $T
echo "--- 4 faults"
python mine/faults.py
echo "--- 5 neighbours"
python -m pytest -q -p no:cacheprovider tests/open_population/test_acs_reader.py tests/open_population/test_conventions.py tests/open_population/test_events.py tests/open_population/test_exits.py tests/open_population/test_births.py tests/open_population/test_gates.py tests/open_population/test_harness.py tests/open_population/test_schedule.py 2>&1 | tail -5
python -m pytest -q -p no:cacheprovider tests/test_registry_compatibility.py tests/test_gate2b_registry_compatibility.py tests/test_track_b_exposure_inventory.py tests/baselines/test_isolation.py 2>&1 | tail -8
echo "--- 6 which files changed"
git status --short | head
