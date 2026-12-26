T=tests/joined/test_opening_records.py
S=src/populace_dynamics/joined/opening_records.py
black -q --diff -l 79 $T $S | head -60
ruff check --select E,W,F,I,B,UP --ignore E501 $T $S | tail -30
for f in $T tests/joined/test_run_calendar.py tests/joined/test_yearly_table.py; do echo "== $f"; python -m pytest -q -x --maxfail=30 --tb=short -p no:cacheprovider $f 2>&1 | grep -E "^E  |^FAILED|passed|failed|^tests.*Error" | cut -c1-220 | tail -50; done
echo "== new tests on the old module"
cp $S keep.py; cp old/$S $S
python -m pytest -q --tb=no -p no:cacheprovider $T 2>&1 | grep -E "^FAILED|^ERROR|passed|failed" | cut -c1-160 | tail -80
cp keep.py $S
