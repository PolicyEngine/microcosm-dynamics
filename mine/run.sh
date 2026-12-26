S=src/populace_dynamics/award_share_score.py
T=tests/test_award_share_score.py
Q="python -m pytest -q -p no:cacheprovider -p standins --tb=line "
export PYTHONPATH=$PWD/src:$PWD/mine
cp $S keep.py
echo "== the new tests on the old module"
cp old/$S $S
$Q --tb=no $T | grep -E "^FAILED|passed|failed|rror" | cut -c1-200 | tail -45
cp keep.py $S
echo "== all tests on the new module"
$Q $T | tail -14 | cut -c1-1500
echo "== the old tests on the new module"
cp old/$T tests/test_old_ones.py
$Q --tb=no tests/test_old_ones.py | tail -5 | cut -c1-300
rm tests/test_old_ones.py
echo "== format"
black -q --check -l 79 $S $T; echo "black $?"
black -q --diff -l 79 $S $T | head -40
ruff check --select E,W,F,I,B,UP --ignore E501 $S $T | tail -15
echo "== planted faults"
python mine/faults.py
