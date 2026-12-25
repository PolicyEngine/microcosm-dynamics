export PYTHONPATH=$PWD/src PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
echo "=== the script's output ==="
D=src/populace_dynamics/income_resources
T="tests/income_resources/test_income_concepts.py tests/income_resources/test_poverty_status.py"
echo "== the old modules with the new tests"
mkdir -p mine/new; cp $D/income_concepts.py $D/poverty_status.py mine/new/
cp mine/old/income_concepts.py mine/old/poverty_status.py $D/
python -m pytest -q --tb=no -p no:cacheprovider -rfE $T 2>&1 | grep -E "^FAILED|^ERROR|passed|failed" | cut -c1-260 | tail -40
cp mine/new/income_concepts.py mine/new/poverty_status.py $D/
echo "== the new modules"
python -m pytest -q --tb=short -p no:cacheprovider -rfE $T 2>&1 | tail -40
echo "== faults"
python mine/faults.py
echo "== lint"
F="$D/income_concepts.py $D/poverty_status.py $T"
black --check -l 79 $F || black --diff -q -l 79 $F
ruff check --select E,W,F,I,B,UP --ignore E501 $F
echo "== the tests of called modules"
timeout 700 python -m pytest -q --tb=no -p no:cacheprovider -rfE tests/data/test_cbo2026.py tests/min_benefit_track_m/test_threshold_capture.py tests/min_benefit_track_m/test_threshold_capture_before_2003.py tests/test_barred_imports.py 2>&1 | tail -8
