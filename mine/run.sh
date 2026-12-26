T="tests/test_claim_months.py tests/test_claim_response.py tests/test_claim_table_tests.py tests/test_monthly_claiming.py"
S="src/populace_dynamics/claim_months.py src/populace_dynamics/claim_response.py src/populace_dynamics/claim_table_tests.py src/populace_dynamics/monthly_claiming.py"
black -q --check -l 79 $T $S && echo black ok
ruff check --select E,W,F,I,B,UP --ignore E501 $T $S | tail -5
echo "== now"
for t in $T; do python -m pytest -q --tb=short $t | tail -5; done
echo "== own cases"
python -m pytest -q --tb=short -p no:cacheprovider mine/cases.py | tail -40
echo "== faults"
python mine/faults.py | grep -c "| \["; python mine/faults.py | grep -E "SURVIVED|NOT PLANTED"
python mine/faults_first.py
