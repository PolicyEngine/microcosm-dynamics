export PYTHONPATH=$PWD/src PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
echo "=== the script's output ==="
A="src/populace_dynamics/track_b/ret_years.py tests/test_track_b_ret_years.py"
echo "--- lint"
black --check -l 79 $A 2>&1 | tail -3; ruff check --select E,W,F,I,B,UP --ignore E501 $A | tail -30; ruff check $A | tail -3
sha256sum $A
echo "--- this piece's tests"
timeout 200 python -m pytest -q -p no:cacheprovider --durations=3 tests/test_track_b_ret_years.py 2>&1 | tail -30
echo "--- faults"
timeout 600 python mine/faults.py 2>&1 | tail -90
echo "--- the tests of the modules it calls, and those that look at the whole package"
timeout 340 python -m pytest -q -p no:cacheprovider --durations=3 tests/test_track_b_arf*.py tests/test_track_b_ret_*.py tests/test_track_b_r3_*.py tests/test_track_b_gross_benefits.py tests/test_track_b_exposure_inventory.py 2>&1 | tail -15
