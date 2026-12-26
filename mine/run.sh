export PYTHONPATH=$PWD/src:$PWD
A="tests/test_career_coverage.py tests/test_old_careers.py tests/test_pay_state.py tests/test_wage_path.py"
G=tests/group_breakdowns/test_respondents.py
M="src/populace_dynamics/career_coverage.py src/populace_dynamics/estimates/cola_age_profile.py src/populace_dynamics/estimates/group_breakdown.py src/populace_dynamics/group_breakdowns/respondents.py"
black -q --diff -l 79 $A $G $M | grep -E '^[-+ @]' | head -60
ruff check --select E,W,F,I,B,UP --ignore E501 $A $G $M | tail -20
python mine/stub.py
Q="python -m pytest -q -p no:cacheprovider"
$Q --tb=line $A 2>&1 | tail -3 | cut -c1-200
$Q --tb=short $G 2>&1 | grep -vE '^\.+ ' | tail -30
echo "--- order"; python mine/order.py; python mine/same.py
echo "--- faults"; timeout 700 python mine/faults.py
echo "--- old"
for f in $M; do cp old/$f $f; done
python mine/same.py
$Q --tb=no $G 2>&1 | grep -E 'smallest_count|passed|failed' | sed 's/ - .*//' | cut -c1-140
