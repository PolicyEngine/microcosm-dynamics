export PYTHONPATH=$PWD/src PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
echo "=== the script's output ==="
set -u
export COLUMNS=300
M=src/populace_dynamics/open_population/birth_gate_cells.py
T=tests/open_population/test_birth_gate_cells.py
OLD=tests/open_population/test_birth_gate_cells_old.py
G=src/populace_dynamics/open_population/gates.py
echo "--- style"
black --version | head -1; ruff --version
black --check -l 79 $M $T; echo "black exit $?"
ruff check --select E,W,F,I,B,UP --ignore E501 $M $T; echo "ruff exit $?"
echo "--- the new tests on the main branch as it is"
python -m pytest -q -p no:cacheprovider $T > a.txt 2>&1; echo "exit $?"; tail -3 a.txt
echo "--- run_gate without the default"
cp $G gates_before.txt; cp mine/old_tests.py $OLD
python mine/no_default.py
echo "the old tests:"
python -m pytest -q -p no:cacheprovider --tb=line -rfE $OLD > b.txt 2>&1; echo "exit $?"; tail -1 b.txt
echo "failed or in error: $(grep -cE '^(FAILED|ERROR)' b.txt)"
echo "of them without the word reserved_real_ids: $(grep -E '^(FAILED|ERROR)' b.txt | grep -vc reserved_real_ids)"
grep -E '^(FAILED|ERROR)' b.txt | grep -v reserved_real_ids | head -5
grep -E '^(FAILED|ERROR)' b.txt | head -3
echo "the new tests:"
python -m pytest -q -p no:cacheprovider $T > c.txt 2>&1; echo "exit $?"; tail -3 c.txt
echo "the new tests with the second call as it was:"
cp mine/one_call.py $OLD
python -m pytest -q -p no:cacheprovider --tb=line -rfE $OLD > e.txt 2>&1; echo "exit $?"; tail -2 e.txt
cp gates_before.txt $G; rm $OLD
echo "--- the modules that the draft calls"
python -m pytest -q -p no:cacheprovider tests/open_population/test_conventions.py \
  tests/open_population/test_events.py tests/open_population/test_exits.py tests/open_population/test_gates.py \
  tests/open_population/test_harness.py tests/open_population/test_newborn.py tests/open_population/test_births.py \
  > d.txt 2>&1; echo "exit $?"; tail -4 d.txt
