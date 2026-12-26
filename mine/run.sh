FILES="src/populace_dynamics/benefit_rules.py src/populace_dynamics/projected_deaths_check.py src/populace_dynamics/disabled_worker_deaths_check.py tests/test_benefit_rules.py tests/test_old_benefit_rules.py tests/test_projected_deaths_check.py tests/test_disabled_worker_deaths_check.py scripts/report_disabled_worker_deaths.py"
K="not test_no_new_user and not test_the_helper_has_an_argument"
echo "--- black"; black -q --check -l 79 $FILES && echo clean || black -q --diff -l 79 $FILES | grep '^[+-]' | head -40
echo "--- ruff"; ruff check --select E,W,F,I,B,UP --ignore E501 $FILES | tail -5
for t in benefit_rules old_benefit_rules projected_deaths_check disabled_worker_deaths_check; do echo "$t"; python -m pytest -q --no-header -k "$K" tests/test_$t.py 2>&1 | grep -E '^(E  |FAILED|ERROR)|passed|failed' | cut -c1-200 | tail -20; done
echo "--- extra cases"; cp mine/test_probe.py tests/test_probe.py
python -m pytest -q --no-header -rP tests/test_probe.py 2>&1 | grep -E '^(E  |FAILED|ERROR|COUPLES)|passed|failed' | cut -c1-220 | tail -40
echo "--- which functions of the new tests pass on the old code"
mkdir keep; cp -r src keep/src
for m in benefit_rules projected_deaths_check disabled_worker_deaths_check; do cp old/src/populace_dynamics/$m.py src/populace_dynamics/$m.py; done
for t in projected_deaths_check disabled_worker_deaths_check benefit_rules; do echo "$t"; python -m pytest -q --no-header tests/test_$t.py 2>&1 | grep -E '^FAILED|^ERROR|passed|failed' | sed -E 's/^(FAILED|ERROR) [^:]*::([A-Za-z0-9_]+).*/\2/' | sort | uniq -c | head -90; done
rm -r src; mv keep/src src
echo "--- faults"; timeout 700 python mine/faults.py
