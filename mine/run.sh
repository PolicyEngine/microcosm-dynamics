export PYTHONPATH=$PWD/src:$PWD
T=tests/group_breakdowns/test_respondents.py
S=src/populace_dynamics
M="$S/estimates/cola_age_profile.py $S/estimates/group_breakdown.py $S/group_breakdowns/respondents.py"
black -q --diff -l 79 $T $M | grep -E '^[-+@]' | head -40
ruff check --select E,W,F,I,B,UP --ignore E501 $T $M | tail -20
python mine/stub.py | tail -1
python -m pytest -q -p no:cacheprovider --tb=short $T 2>&1 | grep -vE '^\.+ ' | tail -30 | cut -c1-200
python mine/faults.py
mkdir keep; for f in $M; do cp $f keep/$(basename $f); done
python mine/small.py all > new.txt
for f in $M; do cp old/$f $f; done
python mine/small.py all > old.txt
test -s old.txt && cmp old.txt new.txt && echo "small tables: same numbers, old and new"
for f in $M; do cp keep/$(basename $f) $f; done
python mine/small.py
wc -c old.txt
cat old.txt | cut -c1-7000
