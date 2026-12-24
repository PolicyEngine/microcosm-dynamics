export PYTHONPATH=$PWD/src PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
echo "=== the script's output ==="
M=src/populace_dynamics/earnings_recorder.py
T=tests/test_earnings_recorder.py
echo "## tests before the module exists"
mv $M mine/kept.py
python -m pytest -q --tb=line $T 2>&1 | tail -4
mv mine/kept.py $M
echo "## the new tests"
python -m pytest -q --tb=short --durations=8 $T 2>&1 | tail -60
echo "## format and lint"
black --version; ruff --version
black --check -l 79 $M $T; echo "black $?"
ruff check --select E,W,F,I,B,UP --ignore E501 $M $T; echo "ruff $?"
echo "## faults"
timeout 420 python mine/plant.py; echo "faults $?"
echo "## test files of the modules that it calls"
FILES=$(grep -rlE "reconcile_period|earnings_domain_mask|EarningsDomainAdapter|FlowEvent" tests --include='test_*.py' | grep -vE "earnings_recorder|depletion_cut|adjusted_poverty|uniform_cut_track_u|mint8_table_user_guide|m6_projection_engine|minimum_benefits_comparison|urban2010_|boomers2004_|trust_fund_interest_rates|birth_evidence|track_b_b0_2|holdout_registry" | sort)
FILES="$FILES tests/test_entrant_schedule.py tests/test_forward_earnings_history.py tests/test_person_identity.py tests/test_m6_engine_steps.py"
echo $FILES
timeout 420 python -m pytest -q --tb=line -p no:warnings $FILES 2>&1 | tail -15
echo "end"
