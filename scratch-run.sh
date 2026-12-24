export PYTHONPATH=$PWD/src PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
echo "=== the script's output ==="
A="src/populace_dynamics/track_b/ret_years.py tests/test_track_b_ret_years.py"
Q="python -m pytest -q -p no:cacheprovider --tb=short -rfE"
echo "--- lint"
black --check -l 79 $A 2>&1 | tail -3; ruff check --select E,W,F,I,B,UP --ignore E501 $A | tail -30; ruff check $A | tail -3
sha256sum $A
echo "--- this piece's tests"
timeout 200 $Q tests/test_track_b_ret_years.py 2>&1 | tail -30
echo "--- faults"
timeout 200 python mine/faults.py 2>&1 | grep -v "^ *$" | tail -40
echo "--- the tests of the modules it calls"
timeout 420 $Q tests/test_track_b_arf*.py tests/test_track_b_ret_*.py tests/test_track_b_gross_benefits.py 2>&1 | tail -6
echo "--- the tests that look at the whole package"
timeout 330 $Q --durations=3 tests/test_track_b_r3_*.py tests/test_track_b_exposure_inventory.py 2>&1 | tail -10
