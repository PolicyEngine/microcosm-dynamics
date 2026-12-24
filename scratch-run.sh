export PYTHONPATH=$PWD/src PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
echo "=== the script's output ==="
NEW=src/populace_dynamics/earnings_record.py
TESTS=tests/test_earnings_record.py
echo "== 1. the tests without the module"
mv $NEW mine/held.py
python -m pytest -q -p no:cacheprovider --tb=line $TESTS 2>&1 | tail -4
mv mine/held.py $NEW
echo "== 2. the tests with it"
python -m pytest -q -p no:cacheprovider --durations=5 $TESTS 2>&1 | tail -60
echo "== 3. Black and Ruff"
black --check -l 79 $NEW $TESTS; echo "black $?"
ruff check --select E,W,F,I,B,UP --ignore E501 $NEW $TESTS; echo "ruff $?"
echo "== 4. the faults"
timeout 400 python mine/faults.py; echo "faults $?"
echo "== 5. the tests of the modules it calls"
timeout 600 python -m pytest -q -p no:cacheprovider --tb=short tests/test_covered_payroll.py tests/test_track_b_ret_ledger.py tests/test_track_b_ret_ledger_deductions.py tests/test_track_b_ret_ledger_properties.py 2>&1 | tail -8
echo "== 6. tests that scan the whole package"
SCANS="tests/test_track_b_exposure_inventory.py tests/ss/test_statutory_aime.py tests/test_anchor_provenance_erratum.py"
timeout 420 python -m pytest -q -p no:cacheprovider --tb=no $SCANS 2>&1 | tail -12 | cut -c1-300
echo "== done"
