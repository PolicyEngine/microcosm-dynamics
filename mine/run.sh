F="src/populace_dynamics/joined/opening_records.py tests/joined/test_opening_records.py"
python -m black -q --check -l 79 $F && echo "black ok" || python -m black -q --diff -l 79 $F | head -40
python -m ruff check --no-cache --select E,W,F,I,B,UP --ignore E501 --config 'lint.isort.known-first-party=["populace_dynamics"]' $F | tail -15
python -m pytest -q -p no:cacheprovider --tb=short --durations=6 tests/joined 2>&1 | tail -60
python mine/probe.py 2>&1 | tail -70
python mine/faults.py 2>&1 | tail -45
