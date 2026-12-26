set -u
python -B -W ignore mine/hand.py 2>&1 | tail -90 | cut -c1-190
echo "--- every test"
for t in two_ratio_mortality_check survey_exposure banded_mortality old_survey_deaths; do
  python -B -m pytest -q -p no:cacheprovider -p no:warnings --tb=line tests/test_$t.py > log.txt 2>&1; echo "$t: exit $? $(tail -1 log.txt)"; grep -E '^(FAILED|ERROR)' log.txt | cut -c1-200
done
echo "--- faults"
python -B mine/plant.py 708 $(seq -s, 0 11) 2>&1 | cut -c1-210
python -B mine/plant.py 759 $(seq -s, 0 11) 2>&1 | cut -c1-210
echo "--- form"
F="$(for m in two_ratio_mortality_check survey_exposure banded_mortality; do echo src/populace_dynamics/$m.py tests/test_$m.py; done)"
python -m black -q --check -l 79 $F || python -m black -q --diff -l 79 $F | head -40; echo "black done"
python -m ruff check --no-cache --select E,W,F,I,B,UP --ignore E501 --config 'lint.isort.known-first-party=["populace_dynamics"]' $F | tail -15
