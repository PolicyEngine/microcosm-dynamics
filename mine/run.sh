export PYTHONPATH=$PWD/src:$PWD
S=src/populace_dynamics/engine
M="$S/di_entitlement.py $S/entrant_domains.py"
T="tests/test_di_entitlement_domains.py tests/test_entrant_domains.py tests/test_m6_engine_di_entitlement.py"
black -q --diff -l 79 $M $T | head -120
black -q --check -l 79 $M $T && echo "black clean"
ruff check --select E,W,F,I,B,UP --ignore E501 $M $T | tail -20
for t in $T; do echo "== $t"; python -m pytest -q -p no:cacheprovider --tb=short $t 2>&1 | tail -45 | cut -c1-200; done
mkdir -p new; cp $M new/
for f in $M; do cp old/$f $f; done
echo "== new tests on the old code"
python -m pytest -q -p no:cacheprovider --tb=line tests/test_di_entitlement_domains.py 2>&1 | grep -E "^FAILED|passed|failed" | cut -c1-170 | sed 's/\[.*\]//' | sort | uniq -c
cp new/di_entitlement.py new/entrant_domains.py $S/
echo "== who else uses these modules"
grep -rlE "di_entitlement|entrant_domains" src tests --include=*.py | sort
python mine/faults.py
