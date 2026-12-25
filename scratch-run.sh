export PYTHONPATH=$PWD/src PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
echo "=== the script's output ==="
F="src/populace_dynamics/career_coverage.py src/populace_dynamics/wage_path.py src/populace_dynamics/pay_state.py tests/test_career_coverage.py tests/test_wage_path.py tests/test_pay_state.py tests/test_old_careers.py"
echo "--- black, ruff"; black --check -l 79 $F || black --diff -q -l 79 $F; ruff check --select E,W,F,I,B,UP --ignore E501 $F
echo "--- old rules, new tests"
cp src/populace_dynamics/career_coverage.py mine/new.py
cp mine/old_career_coverage.py src/populace_dynamics/career_coverage.py
python -m pytest -q -rf --tb=line -p no:cacheprovider tests/test_career_coverage.py | tail -40 | cut -c1-330
cp mine/new.py src/populace_dynamics/career_coverage.py
echo "--- new module"
python -m pytest -q -rf --tb=short -p no:cacheprovider tests/test_career_coverage.py tests/test_wage_path.py tests/test_pay_state.py tests/test_old_careers.py | tail -30
echo "--- planted"
python mine/plant.py mine/plants.json
echo "--- called modules"
ls tests/cohorts tests/estimates tests/ss tests/track_a_v2 tests/cola_track_a 2>/dev/null | tr '\n' ' '; echo
ls -d tests/*psid2010* tests/*wage* tests/*taxable* 2>/dev/null | tr '\n' ' '; echo
echo end
