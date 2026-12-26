R=src/populace_dynamics/track_b/ret_params.py
[ -e $R ] || { cp mine/stand_in.py $R; echo "stand-in for ret_params"; }
T=tests/joined/test_opening_records.py
S=src/populace_dynamics/joined/opening_records.py
black -q --diff -l 79 $T $S | head -40
ruff check --select E,W,F,I,B,UP --ignore E501 $T $S | tail -30
for f in $T tests/joined/test_run_calendar.py tests/joined/test_yearly_table.py; do echo "== $f"; python -m pytest -q --tb=short -p no:cacheprovider $f > out.txt 2>&1; r=$?; [ $f = $T ] && ok=$r; grep -E "^E  |^FAILED|^ERROR|^SKIPPED|^tests/.*: in|passed|failed" out.txt | cut -c1-170 | tail -40; done
echo "== new tests on the old module"
cp $S keep.py; cp old/$S $S
python -m pytest -q --tb=no -p no:cacheprovider $T 2>&1 | grep -E "^FAILED|^ERROR|passed|failed" | sed "s/ - .*//; s/.*:://" | tail -60
cp keep.py $S
[ $ok = 0 ] && time python mine/faults.py
