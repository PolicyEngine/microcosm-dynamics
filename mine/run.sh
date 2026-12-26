M=src/populace_dynamics/track_b/ret_years.py
T=tests/test_track_b_ret_years.py
python mine/standin.py
black -q --check -l 79 $M $T; echo "black $?"
ruff check --select E,W,F,I,B,UP --ignore E501 $M $T | grep -E "^[A-Z]+[0-9]+ |-->|Found|passed"
python -m pytest -q -p no:cacheprovider $T 2>&1 | grep -E "^(FAILED|ERROR|E  )|passed|failed" | cut -c1-260 | tail -40
python mine/faults.py
