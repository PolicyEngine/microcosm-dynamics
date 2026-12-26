set -u
S=src/populace_dynamics/income_resources/ssi
T=tests/income_resources
FILES="$S/account_values.py $S/person_status.py $T/test_ssi_account_values.py $T/test_ssi_person_status.py"
echo "--- style"; black -q --diff -l 79 $FILES | head -40; black -q --check -l 79 $FILES && echo black ok
ruff check --no-cache --select E,W,F,I,B,UP --ignore E501 --config 'lint.isort.known-first-party=["populace_dynamics"]' $FILES | tail -12
echo "--- tests"
for t in $T/test_*.py; do echo "$t: $(timeout 400 python -m pytest -q -p no:cacheprovider --tb=short --durations=2 $t 2>&1 | tail -25)"; done
echo "--- new tests on the draft's code, with the new names added to it"
timeout 200 python mine/draft.py
echo "--- faults"
timeout 900 python mine/faults.py
