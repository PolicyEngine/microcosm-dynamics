export PYTHONPATH=$PWD/src PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
echo "=== the script's output ==="
A=src/populace_dynamics/projected_deaths_check.py
B=src/populace_dynamics/disabled_worker_deaths_check.py
S=scripts/report_disabled_worker_deaths.py
T="tests/test_projected_deaths_check.py tests/test_disabled_worker_deaths_check.py"
sha256sum $A $B $S $T
echo "--- black"; black --check -l 79 $A $B $S $T || black --diff -q -l 79 $A $B $S $T
echo "--- ruff"; ruff check --select E,W,F,I,B,UP --ignore E501 --output-format concise $A $B $S $T
echo "--- the piece's tests"; python -m pytest -q -p no:cacheprovider --durations=6 --tb=short $T 2>&1 | tail -70
echo "--- faults"; python mine/faults.py
echo "--- the tests of the modules it calls"
python -m pytest -q -p no:cacheprovider --tb=line tests/test_m6_engine_di_entitlement.py tests/test_di_entitlement_inputs.py tests/test_di_entitlement_validation_oracle.py tests/test_m6_reporting.py tests/data/test_tr2026_artifact.py tests/test_nchs_life_tables.py tests/test_baseline_life_table.py 2>&1 | tail -12
