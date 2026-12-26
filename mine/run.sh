S=src/populace_dynamics/award_share_score.py
T=tests/test_award_share_score.py
Q="python -m pytest -q -p no:cacheprovider -p standins --tb=line "
export PYTHONPATH=$PWD/src:$PWD/mine
cp $S keep.py
echo "== own cases"
python mine/probe.py 2>&1 | cut -c1-300 | tail -90
echo "== the new tests on the old module"
cp old/$S $S
$Q --tb=no $T | grep -E "^FAILED|passed|failed|rror" | cut -c1-170 | tail -40
cp keep.py $S
echo "== all tests on the new module"
$Q $T | tail -9 | cut -c1-600
echo "== the reviewed tests on the new module"
cp old/$T tests/test_old_ones.py
$Q --tb=no tests/test_old_ones.py | grep -E "^FAILED|passed" | cut -c1-200
rm tests/test_old_ones.py
echo "== format"
black -q --check -l 79 $S $T; echo "black $?"
black -q --diff -l 79 $S $T | head -40
ruff check --select E,W,F,I,B,UP --ignore E501 $S $T | tail -15
echo "== planted faults"
python mine/faults.py
