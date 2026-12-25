export PYTHONPATH=$PWD/src PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
echo "=== the script's output ==="
F="src/populace_dynamics/benefit_rules.py tests/test_benefit_rules.py tests/test_old_benefit_rules.py"
echo "--- black, ruff"; black --version; black --check -l 79 $F || black --diff -q -l 79 $F; ruff check --select E,W,F,I,B,UP --ignore E501 $F
echo "--- old module, new tests"
cp src/populace_dynamics/benefit_rules.py mine/new.py
cp mine/old_benefit_rules.py src/populace_dynamics/benefit_rules.py
python -m pytest -q -rf --tb=line -p no:cacheprovider tests/test_benefit_rules.py | tail -25
cp mine/new.py src/populace_dynamics/benefit_rules.py
echo "--- new module"
python -m pytest -q -p no:cacheprovider tests/test_benefit_rules.py tests/test_old_benefit_rules.py | tail -5
echo "--- planted"
python mine/plant.py mine/plants.json
echo "--- called modules"
timeout 180 python -m pytest -q -p no:cacheprovider tests/fra68_track/test_reform.py tests/ss | tail -6
timeout 780 python -m pytest -q --tb=line -p no:cacheprovider tests/test_track_b_gross_benefits*.py tests/test_track_b_insured_status*.py | tail -8
echo "end"
