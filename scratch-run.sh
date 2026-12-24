export PYTHONPATH=$PWD/src PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
echo "=== the script's output ==="
A="src/populace_dynamics/track_b/ret_years.py tests/test_track_b_ret_years.py"
echo "--- lint"; black --version | head -1; ruff --version
black --check -l 79 $A 2>&1 | tail -3; ruff check --select E,W,F,I,B,UP --ignore E501 $A | tail -30; ruff check $A | tail -3
sha256sum $A
echo "--- this piece's tests"
timeout 300 python -m pytest -q -p no:cacheprovider --durations=5 tests/test_track_b_ret_years.py 2>&1 | tail -40
echo "--- faults"
timeout 420 python mine/faults.py 2>&1 | tail -70
echo "--- the tests of the modules it calls"
timeout 400 python -m pytest -q -p no:cacheprovider --durations=5 tests/test_track_b_arf.py tests/test_track_b_ret_grace.py tests/test_track_b_ret_ledger.py tests/test_track_b_ret_params.py tests/test_track_b_ret_ledger_entitlement.py tests/test_track_b_ret_fra_facts.py tests/test_track_b_gross_benefits.py 2>&1 | tail -15
