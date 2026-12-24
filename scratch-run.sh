export PYTHONPATH=$PWD/src PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
echo "=== the script's output ==="
F="src/populace_dynamics/open_population/immigration_gate_cells.py tests/open_population/test_immigration_gate_cells.py"
python --version; python -c "import numpy, pandas; print(numpy.__version__, pandas.__version__)"
echo "--- black and ruff"
black --check -l 79 $F; echo "black exit $?"
ruff check --select E,W,F,I,B,UP --ignore E501 $F; echo "ruff exit $?"
echo "--- the piece's tests"
python -m pytest -q -p no:cacheprovider tests/open_population/test_immigration_gate_cells.py 2>&1 | tail -4
echo "--- tests of the modules it calls"
python -m pytest -q -p no:cacheprovider tests/open_population/test_acs_reader.py tests/open_population/test_acs_bridge.py tests/open_population/test_conventions.py tests/test_entrant_domains.py 2>&1 | tail -3
echo "--- own tests, 400 drawn pools"
python -m pytest -q -p no:cacheprovider mine/test_own.py 2>&1 | tail -3
echo "--- faults"
timeout 420 python mine/check_faults.py
echo "--- tests that list source files, or name this package from outside it"
BAR="depletion_cut|adjusted_poverty|uniform_cut_track_u|mint8_table_user_guide|m6_projection_engine|minimum_benefits_comparison|urban2010_|boomers2004_|trust_fund_interest_rates|birth_evidence|track_b_b0_2|holdout_registry|parity"
MORE=$(grep -rlE "ls-files|ls-tree" tests --include=*.py | xargs grep -lE "src" | grep -vE "$BAR" | sort)
OUT=$(grep -rlE "open_population" tests --include=*.py | grep -vE "^tests/open_population/|$BAR" | sort)
echo "tracked-file lists:" $MORE; echo "name the package:" $OUT
timeout 540 python mine/scans.py $(echo tests/open_population/test_gates.py tests/baselines/test_isolation.py tests/test_track_b_exposure_inventory.py $MORE $OUT tests/estimates/test_sealed_preparation.py | tr ' ' '\n' | awk '!s[$0]++')
