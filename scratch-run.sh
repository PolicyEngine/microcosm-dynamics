export PYTHONPATH=$PWD/src PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
echo "=== the script's output ==="
M=src/populace_dynamics/earnings_recorder.py
T=tests/test_earnings_recorder.py
sha256sum $M $T
echo "## the present tests"
python -m pytest -q --tb=short $T 2>&1 | tail -30 | cut -c1-200
echo "## a second pair of eyes"
cp mine/test_second.py tests/test_second.py
timeout 200 python -m pytest -q --tb=short --durations=4 tests/test_second.py 2>&1 | tail -60 | cut -c1-200
rm tests/test_second.py
echo "## format and lint"
black --check -l 79 $M $T; echo "black $?"
ruff check --select E,W,F,I,B,UP --ignore E501 $M $T; echo "ruff $?"
echo "## faults"
timeout 420 python mine/plant.py; echo "faults $?"
sha256sum $M
echo "## test files of the modules that it calls"
FILES="tests/open_population/test_events.py tests/test_graph_trajectory_accounting.py tests/test_m6_accounting_history.py tests/test_m6_earnings_domain.py tests/test_m6_engine_forward_earnings.py tests/test_m6_stock_flow.py tests/test_entrant_schedule.py tests/test_forward_earnings_history.py tests/test_person_identity.py tests/test_m6_engine_steps.py"
timeout 200 python -m pytest -q --tb=line -p no:warnings $FILES 2>&1 | tail -4 | cut -c1-200
echo "## time and size"
timeout 150 python mine/size.py
echo "## test files that list the source tree"
LIST=$(grep -rlE "rglob\(|glob\(|os\.walk|iter_modules|walk_packages" tests --include='test_*.py' | grep -vE "depletion_cut|adjusted_poverty|uniform_cut_track_u|mint8_table_user_guide|m6_projection_engine|minimum_benefits_comparison|urban2010_|boomers2004_|trust_fund_interest_rates|birth_evidence|tier_counts|track_b_b0_2_counts|holdout_registry|parity|epuf|paper" | xargs grep -lE "src/|populace_dynamics\"|SRC|PACKAGE" | sort)
echo "$LIST" | wc -l
timeout 240 python -m pytest -q --tb=no -p no:warnings $LIST 2>&1 | grep -E "^(FAILED|ERROR)|passed|failed" | cut -c1-160 | tail -25
echo "end"
