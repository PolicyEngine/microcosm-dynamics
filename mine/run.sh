export PYTHONPATH=$PYTHONPATH:$PWD/mine
T=tests/baselines/test_projected_bases.py
I=tests/baselines/test_baseline_invariants.py
B=src/populace_dynamics/baselines
P="python -m pytest -q -p standin -p no:cacheprovider --tb=no"
$P $T | tail -1
$P -rA $I | grep -E "^(PASSED|FAILED)" | sort > new.txt
cp $B/base.py keep.py; cp old/$B/base.py $B/base.py
$P -rA $I | grep -E "^(PASSED|FAILED)" | sort > was.txt
cp keep.py $B/base.py
wc -l new.txt was.txt; cmp new.txt was.txt && echo "same names and reasons on both"
sed 's/.*:://' new.txt | cut -c1-150
