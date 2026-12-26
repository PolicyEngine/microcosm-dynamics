export PYTHONPATH=$PWD/src:$PWD
A="tests/test_career_coverage.py tests/test_old_careers.py tests/test_pay_state.py tests/test_wage_path.py"
G=tests/group_breakdowns/test_respondents.py
S=src/populace_dynamics
M="$S/career_coverage.py $S/pay_state.py $S/wage_path.py $S/estimates/cola_age_profile.py $S/estimates/group_breakdown.py $S/group_breakdowns/respondents.py"
black -q --check -l 79 $A $G $M && echo "black clean"
ruff check --select E,W,F,I,B,UP --ignore E501 $A $G $M | tail -20
python mine/stub.py | tail -2
for t in $A $G; do echo "$t: $(python -m pytest -q -p no:cacheprovider --tb=no $t 2>&1 | tail -1)"; done
python mine/dump.py > new.txt
cp -r src keep
for p in career_coverage.py estimates/cola_age_profile.py estimates/group_breakdown.py group_breakdowns/respondents.py; do cp old/src/populace_dynamics/$p src/populace_dynamics/$p; done
python mine/dump.py > old.txt
python -m pytest -q -p no:cacheprovider --tb=no $G 2>&1 | tail -1
rm -r src; mv keep src
echo "old and new code, tables without source ids:"; diff <(head -3 old.txt) <(head -3 new.txt) && echo "same bytes"
python mine/probe.py 2>&1 | tail -40
python mine/faults.py
