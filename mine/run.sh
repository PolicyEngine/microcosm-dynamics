set -u
CHANGED="src/populace_dynamics/benefit_parameter_path.py src/populace_dynamics/track_b/insured_career.py src/populace_dynamics/track_b/quarter_amounts.py"
TESTS="tests/test_benefit_parameter_path.py tests/test_track_b_insured_career.py tests/test_track_b_quarter_amounts.py"
echo "--- style"; black -q --check -l 79 $CHANGED $TESTS || black -q --diff -l 79 $CHANGED $TESTS | head -60
ruff check --select E,W,F,I,B,UP --ignore E501 $CHANGED $TESTS | tail -15
for t in $TESTS; do echo $t; timeout 300 python -m pytest -q -p no:cacheprovider $t 2>&1 | tail -2; done
mkdir /tmp/before; cp -r src data tests pyproject.toml /tmp/before/; cp -r old/src/. /tmp/before/src/
python mine/numbers_of.py > /tmp/new.json 2>/dev/null
HOME_OF=$PWD; (cd /tmp/before && PYTHONPATH=/tmp/before/src python $HOME_OF/mine/numbers_of.py > /tmp/old.json 2>/dev/null)
python mine/compare.py /tmp/old.json /tmp/new.json
