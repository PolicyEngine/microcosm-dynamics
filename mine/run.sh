export PYTHONPATH=$PWD/src:$PWD
S=src/populace_dynamics/engine
M="$S/di_entitlement.py $S/entrant_domains.py"
T="tests/test_di_entitlement_domains.py tests/test_entrant_domains.py tests/test_m6_engine_di_entitlement.py"
black -q --diff -l 79 $M $T | head -120
black -q --check -l 79 $M $T && echo "black clean"
ruff check --select E,W,F,I,B,UP --ignore E501 $M $T | tail -20
for t in $T; do echo "== $t"; python -m pytest -q -p no:cacheprovider --tb=short $t 2>&1 | tail -15 | cut -c1-200; done
python mine/faults.py
grep -c "^def test" tests/test_di_entitlement_domains.py
