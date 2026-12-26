export PYTHONPATH=$PWD/src:$PWD
A="tests/test_career_coverage.py tests/test_old_careers.py tests/test_pay_state.py tests/test_wage_path.py"
G=tests/group_breakdowns/test_respondents.py
M="src/populace_dynamics/career_coverage.py src/populace_dynamics/estimates/cola_age_profile.py src/populace_dynamics/estimates/group_breakdown.py src/populace_dynamics/group_breakdowns/respondents.py"
black -q --diff -l 79 $A $G $M | grep -E '^[-+ @]' | head -60
ruff check --select E,W,F,I,B,UP --ignore E501 $A $G $M | tail -20
python mine/stub.py
Q="python -m pytest -q -p no:cacheprovider"
echo "--- new"; python mine/dump.py
$Q --tb=short $A 2>&1 | grep -vE '^\.+ ' | tail -40
timeout 400 $Q --tb=short --durations=6 $G 2>&1 | grep -vE '^\.+ ' | tail -70
echo "--- old"
mkdir keep; for f in $M; do cp $f keep/$(basename $f); cp old/$f $f; done
python mine/dump.py
$Q --tb=no $A 2>&1 | grep -E '^FAILED|passed|failed' | sed 's/ - .*//' | cut -c1-140 | head -30
timeout 400 $Q --tb=no $G 2>&1 | grep -E '^FAILED|passed|failed' | sed -e 's/ - .*//' -e 's/\[.*//' | sort | uniq -c | cut -c1-140 | head -40
