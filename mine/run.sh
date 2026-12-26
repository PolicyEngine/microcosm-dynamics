T="tests/joined/test_run_calendar.py tests/joined/test_yearly_table.py"
M=src/populace_dynamics/joined
black -q --check -l 79 $M/run_calendar.py $M/yearly_table.py $T; echo "black $?"
black -q -l 79 --diff $M/run_calendar.py $M/yearly_table.py $T 2>&1 | grep '^[+-]' | head -20
ruff check --select E,W,F,I,B,UP --ignore E501 $M $T 2>&1 | tail -5
for f in run_calendar yearly_table; do echo $f; python -m pytest -q -p no:cacheprovider --tb=short -rs tests/joined/test_$f.py 2>&1 | tail -4; done
timeout 900 python mine/faults.py
