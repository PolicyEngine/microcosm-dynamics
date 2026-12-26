T="tests/joined/test_run_calendar.py tests/joined/test_yearly_table.py"
M=src/populace_dynamics/joined
black -q -l 79 --diff $M/run_calendar.py $M/yearly_table.py $T 2>&1 | grep '^[+-]' | head -60
ruff check --select E,W,F,I,B,UP --ignore E501 $M $T 2>&1 | tail -15
python -m pytest -q -p no:cacheprovider --tb=line $T 2>&1 | tail -40
echo "== old code, new tests"
cp old/$M/*.py $M/
python -m pytest -q -p no:cacheprovider --tb=no -rf $T 2>&1 | grep -E '^FAILED|passed|failed' | sed 's/ - .*//;s/^FAILED tests.joined.//' | sed 's/\[.*//' | sort | uniq -c
