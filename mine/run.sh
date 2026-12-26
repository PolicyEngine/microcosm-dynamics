FILES="src/populace_dynamics/benefit_rules.py src/populace_dynamics/projected_deaths_check.py src/populace_dynamics/disabled_worker_deaths_check.py tests/test_benefit_rules.py tests/test_old_benefit_rules.py tests/test_projected_deaths_check.py tests/test_disabled_worker_deaths_check.py scripts/report_disabled_worker_deaths.py"
K="not test_no_new_user and not test_the_helper_has_an_argument"
echo "--- black"; black -q --check -l 79 $FILES || black -q --diff -l 79 $FILES | grep '^[+-]' | head -60
echo "--- ruff"; ruff check --select E,W,F,I,B,UP --ignore E501 $FILES | tail -15
echo "--- new"; python -m pytest -q --no-header -k "$K" --durations=4 tests/test_benefit_rules.py tests/test_old_benefit_rules.py tests/test_projected_deaths_check.py tests/test_disabled_worker_deaths_check.py 2>&1 | grep -v '^\.' | grep -E '^(E  |FAILED|ERROR|[0-9]+ |[0-9.]+s|=)' | cut -c1-220 | tail -60
echo "--- strangers here"; python - <<'P'
from tests import test_old_benefit_rules as t
print(t._household_strangers(t._trees()))
P
echo "--- new tests on the old code"
for m in benefit_rules projected_deaths_check disabled_worker_deaths_check; do cp src/populace_dynamics/$m.py mine/$m.keep; cp old/src/populace_dynamics/$m.py src/populace_dynamics/$m.py; done
for t in benefit_rules projected_deaths_check disabled_worker_deaths_check; do echo "$t"; python -m pytest -q --no-header tests/test_$t.py 2>&1 | grep -E '^FAILED|^ERROR|passed|failed' | sed -E 's/^(FAILED|ERROR) [^:]*::([a-zA-Z0-9_]*).*/\2/' | sort | uniq -c | cut -c1-120 | tail -40; done
for m in benefit_rules projected_deaths_check disabled_worker_deaths_check; do cp mine/$m.keep src/populace_dynamics/$m.py; done
echo "--- faults"; timeout 700 python mine/faults.py
