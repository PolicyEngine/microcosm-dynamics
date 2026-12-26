FILES="src/populace_dynamics/benefit_rules.py src/populace_dynamics/projected_deaths_check.py src/populace_dynamics/disabled_worker_deaths_check.py tests/test_benefit_rules.py tests/test_old_benefit_rules.py tests/test_projected_deaths_check.py tests/test_disabled_worker_deaths_check.py scripts/report_disabled_worker_deaths.py"
K="not test_no_new_user and not test_the_helper_has_an_argument"
echo "--- black"; black -q --check -l 79 $FILES && echo clean || black -q --diff -l 79 $FILES | grep '^[+-]' | head -40
echo "--- ruff"; ruff check --select E,W,F,I,B,UP --ignore E501 $FILES | tail -5
for t in benefit_rules old_benefit_rules projected_deaths_check disabled_worker_deaths_check; do echo "$t"; python -m pytest -q --no-header -k "$K" tests/test_$t.py 2>&1 | grep -E '^(E  |FAILED|ERROR)|passed|failed' | cut -c1-200 | tail -20; done
echo "--- extra cases"; cp mine/test_probe.py tests/test_probe.py
python -m pytest -q --no-header -rP tests/test_probe.py 2>&1 | grep -E '^(E  |FAILED|ERROR|COUPLES)|passed|failed' | cut -c1-220 | tail -40
echo "--- the guard as the reader saw it, with the new cases"
cp tests/test_old_benefit_rules.py keep_guard.py
python - <<'X'
import re
from pathlib import Path
new, old = Path("tests/test_old_benefit_rules.py").read_text(), Path("old/tests/test_old_benefit_rules.py").read_text()
at = new.index("def _household_strangers"); end = new.index("\ndef test_no_new_user_of_the_old_family_payments")
body = new[at:end].replace(" or _without_a_span(tree)", "")
s = new.index("def _strangers("); e = new.index("\ndef test_the_scan_sees")
h = new.index("HELPED = ")
Path("tests/test_guard_old.py").write_text(old.replace("import ast\n", "import ast\nimport pytest\n", 1) + ("" if "HELPER =" in old else '\nHELPER = "survivor_months_early"\n') + "\n\n" + body + "\n\n" + new[s:e] + "\n\n" + new[h:])
X
python -m pytest -q --no-header -k "helper_without or helper_with_its" tests/test_guard_old.py 2>&1 | grep -E '^(E  |FAILED|ERROR)|passed|failed' | cut -c1-160 | tail -14; rm tests/test_guard_old.py
echo "--- faults"; timeout 850 python mine/faults.py; cat src/populace_dynamics/benefit_rules.py tests/test_benefit_rules.py | wc -l
