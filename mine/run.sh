M=src/populace_dynamics/track_b/ret_years.py
T=tests/test_track_b_ret_years.py
python mine/standin.py
black -q --check -l 79 $M $T; echo "black $?"
cp $M new.py; cp $T newtest.py
echo "--- the old tests on the old module"
cp old/$M $M; cp old/$T $T
python -m pytest -q -p no:cacheprovider $T 2>&1 | grep -E "^(FAILED|ERROR|E  )|passed|failed" | cut -c1-200 | tail -20
echo "--- the new tests on the old module"
cp newtest.py $T
python -m pytest -q -p no:cacheprovider $T 2>&1 | grep -E "^(FAILED|ERROR)|passed|failed" | cut -c1-170 | tail -60
echo "--- the old tests on the new module"
cp new.py $M; cp old/$T $T
python -m pytest -q -p no:cacheprovider $T 2>&1 | grep -E "^(FAILED|ERROR)|passed|failed" | cut -c1-230 | tail -30
echo "--- the new tests on the new module"
cp newtest.py $T
time python -m pytest -q -p no:cacheprovider $T 2>&1 | grep -E "^(FAILED|ERROR|E  )|passed|failed" | cut -c1-260 | tail -70
