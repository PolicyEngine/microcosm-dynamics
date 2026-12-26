export PYTHONPATH=$PWD/src:$PWD
S=src/populace_dynamics
M="$S/beneficiary_type.py $S/priced_household.py $S/benefit_totals.py"
T="tests/test_beneficiary_type.py tests/test_priced_household.py tests/test_benefit_totals.py"
black -q --diff -l 79 $M $T | head -60
black -q --check -l 79 $M $T && echo "black clean"
ruff check --select E,W,F,I,B,UP --ignore E501 $M $T | tail -20
for t in $T; do echo "== $t"; python -m pytest -q -p no:cacheprovider --tb=short $t 2>&1 | tail -40 | cut -c1-170; done
N="python -m pytest -q -p no:cacheprovider --tb=no"
mkdir -p new; cp $M new/
for f in priced_household benefit_totals; do
  cp old/$S/$f.py $S/$f.py
  echo "== new tests on the old $f"
  $N tests/test_priced_household.py tests/test_benefit_totals.py 2>&1 | grep -E "^FAILED|^ERROR|passed|failed" | cut -c1-150
  cp new/$f.py $S/$f.py
done
python mine/faults.py
