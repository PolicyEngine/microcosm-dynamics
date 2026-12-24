export PYTHONPATH=$PWD/src PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
echo "=== the script's output ==="
NEW=src/populace_dynamics/benefit_totals.py
TESTS=tests/test_benefit_totals.py
cp mine/test_own.py tests/test_second_check.py
cp mine/first_version.py tests/test_first_version.py
echo "== 1. the tests"
python -m pytest -q -p no:cacheprovider --tb=short $TESTS 2>&1 | tail -40 | cut -c1-220
echo "== 2. the second check's own tests"
python -m pytest -q -s -p no:cacheprovider --tb=short tests/test_second_check.py 2>&1 | tail -90 | cut -c1-220
echo "== 3. Black and Ruff"
black --check -l 79 $NEW $TESTS; echo "black $?"
ruff check --select E,W,F,I,B,UP --ignore E501 $NEW $TESTS; echo "ruff $?"
echo "== 4. the five faults"
timeout 400 python mine/faults.py 2>&1 | cut -c1-260; echo "faults ${PIPESTATUS[0]}"
rm tests/test_first_version.py tests/test_second_check.py
echo "== 5. tests that scan the whole package"
SCANS="tests/test_track_b_exposure_inventory.py tests/ss/test_statutory_aime.py tests/test_anchor_provenance_erratum.py tests/test_registry_compatibility.py tests/test_gate2b_registry_compatibility.py"
timeout 300 python -m pytest -q -p no:cacheprovider --tb=line $SCANS 2>&1 | tail -4 | cut -c1-260
echo "== 6. the tests of the modules it calls"
timeout 480 python -m pytest -q -p no:cacheprovider --tb=line tests/test_track_b_gross_benefits*.py tests/ss/test_benefits.py tests/ss/test_aux_benefits.py 2>&1 | tail -2 | cut -c1-260
echo "== done"
