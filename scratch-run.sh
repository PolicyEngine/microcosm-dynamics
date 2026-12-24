export PYTHONPATH=$PWD/src PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
echo "=== the script's output ==="
M=src/populace_dynamics/earnings_recorder.py
T=tests/test_earnings_recorder.py
sha256sum $M $T
echo "## the new tests"
python -m pytest -q --tb=short --durations=5 $T 2>&1 | tail -50
echo "## format and lint"
black --check -l 79 $M $T; echo "black $?"
ruff check --select E,W,F,I,B,UP --ignore E501 $M $T; echo "ruff $?"
echo "## faults"
timeout 420 python mine/plant.py; echo "faults $?"
echo "## one more fault: the age limit one year off"
cp $M mine/kept.py
sed -i 's/drawn & (age >= _FIRST_DRAWN_AGE)/drawn \& (age > _FIRST_DRAWN_AGE)/' $M
cmp -s $M mine/kept.py && echo "not planted"
python -m pytest -q --tb=line $T 2>&1 | grep -E "^FAILED|passed|failed" | cut -c1-140
cp mine/kept.py $M; sha256sum $M
echo "## test files of the modules that it calls"
FILES="tests/open_population/test_events.py tests/test_graph_trajectory_accounting.py tests/test_m6_accounting_history.py tests/test_m6_earnings_domain.py tests/test_m6_engine_forward_earnings.py tests/test_m6_stock_flow.py tests/test_entrant_schedule.py tests/test_forward_earnings_history.py tests/test_person_identity.py tests/test_m6_engine_steps.py"
timeout 420 python -m pytest -q --tb=line -rs -p no:warnings $FILES 2>&1 | grep -vE "^[.s]+ " | cut -c1-200 | tail -20
echo "end"
