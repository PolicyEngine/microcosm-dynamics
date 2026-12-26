export PYTHONPATH=$PWD/src:$PWD
A="tests/test_career_coverage.py tests/test_old_careers.py tests/test_pay_state.py tests/test_wage_path.py"
G=tests/group_breakdowns/test_respondents.py
M="src/populace_dynamics/career_coverage.py src/populace_dynamics/pay_state.py src/populace_dynamics/wage_path.py src/populace_dynamics/estimates/cola_age_profile.py src/populace_dynamics/estimates/group_breakdown.py src/populace_dynamics/group_breakdowns/respondents.py"
black -q --check -l 79 $A $G $M && echo "black clean"
ruff check --select E,W,F,I,B,UP --ignore E501 $A $G $M | tail -20
python mine/stub.py
Q="python -m pytest -q -p no:cacheprovider"
for t in $A $G; do echo "$t: $($Q --tb=no $t 2>&1 | tail -1)"; done
python mine/dump.py
python mine/faults.py
