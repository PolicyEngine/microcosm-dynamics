set -u
S=src/populace_dynamics/income_resources/ssi
T=tests/income_resources
FILES="$S/account_values.py $S/person_status.py $T/test_ssi_account_values.py $T/test_ssi_person_status.py"
echo "--- style"; black -q --diff -l 79 $FILES | head -40; black -q --check -l 79 $FILES && echo black ok
ruff check --no-cache --select E,W,F,I,B,UP --ignore E501 --config 'lint.isort.known-first-party=["populace_dynamics"]' $FILES | tail -12
echo "--- tests"
for t in $T/test_*.py; do echo "$t: $(timeout 400 python -m pytest -q -p no:cacheprovider --tb=short $t 2>&1 | tail -1)"; done
echo "--- before"; python mine/before.py
echo "--- probe"; timeout 200 python mine/probe.py 2>&1 | head -3
echo "--- faults"
timeout 500 python mine/faults_one.py | grep -E 'MISSED|NOT PLANTED|caught'
timeout 300 python mine/faults_two.py | grep -E 'MISSED|NOT PLANTED|caught|:'
