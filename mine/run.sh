T="tests/test_claim_months.py tests/test_claim_response.py tests/test_claim_table_tests.py tests/test_monthly_claiming.py"
S="src/populace_dynamics/claim_months.py src/populace_dynamics/claim_response.py src/populace_dynamics/claim_table_tests.py src/populace_dynamics/monthly_claiming.py"
black -q --check -l 79 $T $S && echo black ok || black -q --diff -l 79 $T $S | grep '^[-+]' | head -60
ruff check --select E,W,F,I,B,UP --ignore E501 $T $S | tail -20
echo "== now"
for t in $T; do python -m pytest -q --tb=short $t | tail -25; done
echo "== new tests on the old code"
mkdir keep; cp $S keep/
for s in $S; do cp old/$s $s; done
for t in $T; do python -m pytest -q --tb=no -rfE $t | grep -E "^(FAILED|ERROR)|passed|failed" | cut -c1-110 | tail -4; done
cp keep/* src/populace_dynamics/
echo "== faults"
time python mine/faults.py
