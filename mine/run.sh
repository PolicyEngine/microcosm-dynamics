F="src/populace_dynamics/joined/opening_records.py tests/joined/test_opening_records.py"
python -m black -q --check -l 79 $F && echo "black ok" || python -m black -q --diff -l 79 $F | head -40
python -m ruff check --no-cache --select E,W,F,I,B,UP --ignore E501 --config 'lint.isort.known-first-party=["populace_dynamics"]' $F | tail -15
for T in tests/joined/test_*.py; do echo "$T: $(python -m pytest -q -p no:cacheprovider --tb=short $T 2>&1 | grep -E '^(FAILED|ERROR|E  )|passed|failed' | tail -12)"; done
python mine/tries.py 2>&1 | tail -60
python mine/faults.py 2>&1 | tail -45
