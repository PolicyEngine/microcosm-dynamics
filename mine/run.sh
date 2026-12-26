set -u
D=src/populace_dynamics
python -B -W ignore mine/hand.py 2>&1 | grep -c '^ok'; python -B -W ignore mine/hand.py 2>&1 | grep -E '^BAD|Error|Traceback' | grep -v -- '->'
echo "--- every test"
for t in two_ratio_mortality_check survey_exposure banded_mortality old_survey_deaths; do
  python -B -m pytest -q -p no:cacheprovider -p no:warnings --tb=line tests/test_$t.py > log.txt 2>&1; echo "$t: exit $? $(tail -1 log.txt)"; grep -E '^(FAILED|ERROR)' log.txt | cut -c1-200
done
echo "--- good inputs, before and after"
python -B scripts/report_two_ratio_mortality_check.py --out new.json > /dev/null; echo "new $?"
mkdir now; cp $D/two_ratio_mortality_check.py now/; cp old/$D/two_ratio_mortality_check.py $D/
python -B scripts/report_two_ratio_mortality_check.py --out old.json > /dev/null; echo "old $?"
cp now/two_ratio_mortality_check.py $D/
python -B mine/same.py 2>&1 | tail -6
grep -o '"2023 65_and_over": "[a-z0-9_]*' new.json
echo "--- faults"
python -B mine/plant.py 708 4,8 2>&1 | cut -c1-210
python -B mine/plant0.py 708 $(seq -s, 0 29) > f.txt 2>&1; grep -v CAUGHT f.txt | cut -c1-200; echo "708 caught $(grep -c CAUGHT f.txt)"
python -B mine/plant0.py 759 $(seq -s, 0 22) > f.txt 2>&1; grep -v CAUGHT f.txt | cut -c1-200; echo "759 caught $(grep -c CAUGHT f.txt)"
echo "--- form"
F="$(for m in two_ratio_mortality_check survey_exposure banded_mortality; do echo $D/$m.py tests/test_$m.py; done)"
python -m black -q --check -l 79 $F || python -m black -q --diff -l 79 $F | head -40; echo "black done"
python -m ruff check --no-cache --select E,W,F,I,B,UP --ignore E501 --config 'lint.isort.known-first-party=["populace_dynamics"]' $F | tail -15
