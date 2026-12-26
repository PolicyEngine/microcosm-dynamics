M=src/populace_dynamics/track_b/ret_years.py
T=tests/test_track_b_ret_years.py
black --version; black -q --check -l 79 $M $T; echo "black $?"
ruff check --select E,W,F,I,B,UP --ignore E501 $M $T | tail -15
python -m pytest -q -p no:cacheprovider $T 2>&1 | grep -E "^(FAILED|ERROR|E  )|passed|failed" | cut -c1-260 | tail -70
cp $M new.py
cp old/$M $M
echo "--- new tests on the old module"
python -m pytest -q -p no:cacheprovider $T 2>&1 | grep -E "^(FAILED|ERROR)|passed|failed" | cut -c1-150 | tail -60
cp new.py $M
