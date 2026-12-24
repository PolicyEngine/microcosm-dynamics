export PYTHONPATH=$PWD/src PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
echo "=== the script's output ==="
NEW=src/populace_dynamics/earnings_record.py
TESTS=tests/test_earnings_record.py
echo "== 1. the piece's tests"
python -m pytest -q -p no:cacheprovider --tb=short $TESTS 2>&1 | tail -8
echo "== 2. the second tests"
python -m pytest -q -p no:cacheprovider --tb=short mine/test_second_check.py 2>&1 | tail -4
echo "== 3. Black and Ruff"
black --check -l 79 $NEW $TESTS; echo "black $?"
ruff check --select E,W,F,I,B,UP --ignore E501 $NEW $TESTS; echo "ruff $?"
echo "== 4. my five faults"
timeout 200 python mine/planted.py $TESTS; echo "missed $?"
echo "== 5. eight further faults"
timeout 200 python mine/further.py $TESTS; echo "missed $?"
echo "== 6. the first five faults, again"
timeout 200 python mine/faults.py | grep -E "^##|whole|^clean"; echo "faults ${PIPESTATUS[0]}"
echo "== 7. the modules it calls"
timeout 300 python -m pytest -q -p no:cacheprovider --tb=short tests/test_covered_payroll.py tests/test_track_b_ret_ledger.py tests/test_track_b_ret_ledger_deductions.py tests/test_track_b_ret_ledger_properties.py 2>&1 | tail -4
echo "== 8. tests that scan the whole package"
timeout 420 python -m pytest -q -p no:cacheprovider --tb=no tests/test_track_b_exposure_inventory.py tests/ss/test_statutory_aime.py tests/test_anchor_provenance_erratum.py 2>&1 | tail -4 | cut -c1-300
git status --short | head
echo "== done"
