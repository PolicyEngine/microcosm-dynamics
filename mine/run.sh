M=src/populace_dynamics/joined/lives_book.py; T=tests/joined/test_lives_book.py
export PYTHONPATH=$PWD/src:$PWD
echo "--- black, ruff"; python -m black -q --check -l 79 $M $T; echo "black $?"
python -m black -l 79 --diff -q $M $T | head -40
python -m ruff check --no-cache --select E,W,F,I,B,UP --ignore E501 --config 'lint.isort.known-first-party=["populace_dynamics"]' $M $T | tail -15
echo "--- all tests of the three files"
python -m pytest -q -p no:cacheprovider --tb=short -rs --durations=4 tests/joined 2>&1 | grep -v '^\.*\s*\[' | tail -45 | cut -c1-260
echo "--- the four new tests on the module before the last repairs"
cp $M mine/now.keep; patch -s -p1 < mine/back.patch; echo "patch $?"
python -m pytest -q -p no:cacheprovider --tb=line $T -k "after_one_without or touches_only or needs_no_name or hears_of_nobody" 2>&1 | tail -9 | cut -c1-260
cp mine/now.keep $M
echo "--- open cases"; timeout 60 python mine/open_cases.py 2>&1 | tail -12 | cut -c1-400
echo "--- planted faults, one at a time"
timeout 420 python mine/plant.py mine/state.json 2>&1 | grep -v '^caught' | tail -20 | cut -c1-260
python -c "import json; d = json.load(open('mine/state.json')); [print(k, '->', v.get('caught', 'LIVES')[:90]) for k, v in d.items()]"
echo "--- wild histories"
for how in mix one early "mix dense" "one dense"; do
  BUDGET=70 timeout 100 python mine/wild.py 1000 9000 $how 2>&1 | cut -c1-420 | tail -7
done
