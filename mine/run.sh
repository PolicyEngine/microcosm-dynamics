export PYTHONPATH=$PWD/src:$PWD
T=tests/group_breakdowns/test_respondents.py
S=src/populace_dynamics
M="$S/estimates/cola_age_profile.py $S/estimates/group_breakdown.py $S/group_breakdowns/respondents.py"
black -q --diff -l 79 $T $M | grep -E '^[-+@]' | head -60
ruff check --select E,W,F,I,B,UP --ignore E501 $T $M | tail -20
python mine/stub.py | tail -3
Q="python -m pytest -q -p no:cacheprovider"
echo "--- new"
python mine/dump.py new.json size
$Q --tb=short --durations=6 $T 2>&1 | grep -vE '^\.+ ' | tail -90 | cut -c1-200
echo "--- old"
for f in $M; do cp old/$f $f; done
python mine/dump.py old.json
python mine/same.py
$Q --tb=no $T 2>&1 | grep -E '^FAILED|passed|failed' | sed -e 's/ - .*//' -e 's/^FAILED [^:]*:://' | cut -c1-140
