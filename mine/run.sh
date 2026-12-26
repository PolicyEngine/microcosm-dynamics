T="tests/test_claim_months.py tests/test_claim_response.py tests/test_claim_table_tests.py tests/test_monthly_claiming.py"
S="src/populace_dynamics/claim_months.py src/populace_dynamics/claim_response.py src/populace_dynamics/claim_table_tests.py src/populace_dynamics/monthly_claiming.py"
black -q --check -l 79 $T $S && echo black ok
ruff check --select E,W,F,I,B,UP --ignore E501 $T $S | tail -5
echo "== now"
for t in $T; do python -m pytest -q --tb=short $t | tail -5; done
echo "== own cases"
python -m pytest -q --tb=short -p no:cacheprovider mine/cases.py | tail -40
echo "== new tests on the old code"
mkdir keep; cp $S keep/
for s in $S; do cp old/$s $s; done
for t in $T; do python -m pytest -q --tb=no -rfE $t | grep -E "^(FAILED|ERROR)|passed|failed" | sed 's/ - .*//;s/^.*:://;s/\[.*//' | sort | uniq -c; done
echo "== own cases on the old code"
python -m pytest -q --tb=no -rfE -p no:cacheprovider mine/cases.py | tail -12 | cut -c1-110
cp keep/* src/populace_dynamics/
echo "== faults"
time python mine/faults.py
