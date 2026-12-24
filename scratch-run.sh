export PYTHONPATH=$PWD/src PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
echo "=== the script's output ==="
NEW=src/populace_dynamics/benefit_totals.py
TESTS=tests/test_benefit_totals.py
echo "== 1. the tests"
python -m pytest -q -p no:cacheprovider --tb=short --durations=3 $TESTS 2>&1 | tail -80 | cut -c1-220
echo "== 2. Black and Ruff"
black --check -l 79 $NEW $TESTS; echo "black $?"
ruff check --select E,W,F,I,B,UP --ignore E501 $NEW $TESTS; echo "ruff $?"
echo "== 3. the faults"
timeout 300 python mine/faults.py 2>&1 | cut -c1-260; echo "faults ${PIPESTATUS[0]}"
echo "== 4. how long it takes"
timeout 120 python mine/speed.py
echo "== 5. tests that scan the whole package"
SCANS="tests/test_track_b_exposure_inventory.py tests/ss/test_statutory_aime.py tests/test_anchor_provenance_erratum.py tests/test_registry_compatibility.py tests/test_gate2b_registry_compatibility.py"
timeout 300 python -m pytest -q -p no:cacheprovider --tb=no $SCANS 2>&1 | tail -12 | cut -c1-260
echo "== 6. the tests of the modules it calls"
timeout 540 python -m pytest -q -p no:cacheprovider --tb=line tests/test_track_b_gross_benefits*.py tests/ss/test_benefits.py tests/ss/test_aux_benefits.py 2>&1 | tail -12 | cut -c1-260
echo "== done"
