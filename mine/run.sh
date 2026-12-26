FILES="src/populace_dynamics/benefit_rules.py src/populace_dynamics/projected_deaths_check.py src/populace_dynamics/disabled_worker_deaths_check.py tests/test_benefit_rules.py tests/test_old_benefit_rules.py tests/test_projected_deaths_check.py tests/test_disabled_worker_deaths_check.py scripts/report_disabled_worker_deaths.py"
K="not test_no_new_user and not test_the_helper_has_an_argument"
echo "--- black"; black -q --check -l 79 $FILES && echo clean || black -q --diff -l 79 $FILES | grep '^[+-]' | head -40
echo "--- ruff"; ruff check --select E,W,F,I,B,UP --ignore E501 $FILES | tail -5
for t in benefit_rules old_benefit_rules projected_deaths_check disabled_worker_deaths_check; do echo "$t"; python -m pytest -q --no-header -k "$K" tests/test_$t.py 2>&1 | grep -E '^(E  |FAILED|ERROR)|passed|failed' | cut -c1-200 | tail -20; done
echo "--- faults"; timeout 600 python mine/faults.py
