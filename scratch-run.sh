export PYTHONPATH=$PWD/src PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
echo "=== the script's output ==="
F="src/populace_dynamics/open_population/immigration_gate_cells.py tests/open_population/test_immigration_gate_cells.py"
python --version; python -c "import numpy, pandas; print(numpy.__version__, pandas.__version__)"
echo "--- black and ruff"
black --check -l 79 $F; echo "black exit $?"
ruff check --select E,W,F,I,B,UP --ignore E501 $F; echo "ruff exit $?"
echo "--- own tests, 400 drawn pools"
python -m pytest -q -p no:cacheprovider -rP --durations=3 mine/test_own.py 2>&1 | tail -25 | cut -c1-200
echo "--- the piece's tests"
python -m pytest -q -p no:cacheprovider tests/open_population/test_immigration_gate_cells.py 2>&1 | tail -4
echo "--- faults"
timeout 600 python mine/check_faults.py
echo "--- tests that list source files"
BAR="depletion_cut|adjusted_poverty|uniform_cut_track_u|mint8_table_user_guide|m6_projection_engine|minimum_benefits_comparison|urban2010_|boomers2004_|trust_fund_interest_rates|birth_evidence|track_b_b0_2|holdout_registry|parity"
LIST=$(grep -rlE "rglob\(|glob\(|os\.walk|iterdir\(" tests --include=*.py | xargs grep -lE "[\"'/]src[\"'/]|populace_dynamics.__file__" | grep -vE "$BAR" | sort)
echo "$LIST" | head -60; echo "$LIST" | wc -l
timeout 300 python -m pytest -q --tb=no -p no:cacheprovider $LIST 2>&1 | grep -E "^FAILED|^ERROR|passed|failed" | sed 's/ - .*//' | grep -vE "$BAR" | head -40
