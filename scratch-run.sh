export PYTHONPATH=$PWD/src PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
echo "=== the script's output ==="
M=src/populace_dynamics/earnings_recorder.py
T=tests/test_earnings_recorder.py
sha256sum $M $T
echo "## the present tests"
python -m pytest -q --tb=short $T 2>&1 | tail -30 | cut -c1-200
echo "## a second pair of eyes"
cp mine/test_second.py tests/test_second.py
timeout 100 python -m pytest -q --tb=short -p no:warnings tests/test_second.py 2>&1 | tail -20 | cut -c1-200
rm tests/test_second.py
echo "## format and lint"
black --check -l 79 $M $T; echo "black $?"
ruff check --select E,W,F,I,B,UP --ignore E501 $M $T; echo "ruff $?"
echo "## an odd year at 15"
python mine/odd_year.py; echo "odd $?"
echo "## the brief's faults"
timeout 200 python mine/brief_faults.py; echo "faults $?"
echo "## the other faults"
timeout 200 python mine/plant.py; echo "faults $?"
sha256sum $M
echo "## test files of the modules that it calls"
FILES="tests/open_population/test_events.py tests/test_graph_trajectory_accounting.py tests/test_m6_accounting_history.py tests/test_m6_earnings_domain.py tests/test_m6_engine_forward_earnings.py tests/test_m6_stock_flow.py tests/test_entrant_schedule.py tests/test_forward_earnings_history.py tests/test_person_identity.py tests/test_m6_engine_steps.py"
timeout 100 python -m pytest -q --tb=line -p no:warnings $FILES 2>&1 | tail -2 | cut -c1-200
echo "## test files that list the source tree"
timeout 480 bash mine/tree.sh; echo "tree $?"
sha256sum $M $T
echo "end"
