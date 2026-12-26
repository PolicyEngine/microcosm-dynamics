export PYTHONPATH=$PWD/src:$PWD
S=src/populace_dynamics
M="$S/beneficiary_type.py $S/priced_household.py $S/benefit_totals.py"
T="tests/test_beneficiary_type.py tests/test_priced_household.py tests/test_benefit_totals.py"
black -q --check -l 79 $M $T && echo "black clean"
ruff check --select E,W,F,I,B,UP --ignore E501 $M $T | tail -20
python mine/stubs.py
for t in $T; do echo "== $t"; python -m pytest -q -p no:cacheprovider --tb=short $t 2>&1 | tail -30 | cut -c1-170; done
echo "== own cases"
python -m pytest -q -p no:cacheprovider --tb=short mine/test_cases.py 2>&1 | tail -60 | cut -c1-170
echo "== old code, new tests"
mkdir keep; cp $M keep/
for m in $M; do cp old/$m $m; done
python -m pytest -q -p no:cacheprovider --tb=no $T 2>&1 | tail -40 | cut -c1-150
cp keep/* $S/
python mine/faults.py
