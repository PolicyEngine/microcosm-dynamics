S=src/populace_dynamics/award_share_score.py
T=tests/test_award_share_score.py
export PYTHONPATH=$PWD/src:$PWD/mine
echo "== every test on the final code"
python -m pytest -q -p no:cacheprovider -p standins --tb=no $T | grep -E "^FAILED|^ERROR|passed" | cut -c1-200
black -q --check -l 79 $S $T; echo "black $?"
ruff check --select E,W,F,I,B,UP --ignore E501 $S $T | tail -15
python mine/faults_first.py
python mine/faults.py | cut -c1-120
git status --short $S | head -3
