export PYTHONPATH=$PWD/src:$PWD
T=tests/group_breakdowns/test_respondents.py
S=src/populace_dynamics
M="$S/estimates/cola_age_profile.py $S/estimates/group_breakdown.py $S/group_breakdowns/respondents.py"
black -q --diff -l 79 $T $M | grep -E '^[-+@]' | head -40
ruff check --select E,W,F,I,B,UP --ignore E501 $T $M | tail -20
python mine/stub.py | tail -1
python -m pytest -q -p no:cacheprovider --tb=short $T 2>&1 | grep -vE '^\.+ ' | tail -40 | cut -c1-200
mkdir keep; for f in $M; do cp $f keep/$(basename $f); done
python mine/dump.py new.json
G=$S/estimates/group_breakdown.py
sed -i 's/^        total = math.fsum(values.tolist())$/        total = math.fsum(values.tolist()) * (1 + 2**-51)/' $G
cmp -s $G keep/group_breakdown.py && echo "control not planted"
python mine/dump.py moved.json
for f in $M; do cp old/$f $f; done
python mine/dump.py old.json
python mine/same.py old.json new.json
echo "--- control: every weighted sum of the group tables moves in its last digit"
python mine/same.py old.json moved.json
for f in $M; do cp keep/$(basename $f) $f; done
python mine/faults.py
