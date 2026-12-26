export PYTHONPATH=$PWD/src:$PWD
S=src/populace_dynamics/engine
M="$S/di_entitlement.py $S/entrant_domains.py"
T="tests/test_di_entitlement_domains.py tests/test_entrant_domains.py tests/test_m6_engine_di_entitlement.py"
black -q --diff -l 79 $M $T | head -60
black -q --check -l 79 $M $T && echo "black clean"
ruff check --select E,W,F,I,B,UP --ignore E501 $M $T | tail -20
for t in $T; do echo "== $t"; python -m pytest -q -p no:cacheprovider --tb=short $t 2>&1 | tail -15 | cut -c1-200; done
python mine/compare.py > new.txt 2> new.err; tail -3 new.err | cut -c1-200
mkdir keep; cp $M keep/
for m in $M; do cp old/$m $m; done
echo "== the old code"
python -m pytest -q -p no:cacheprovider --tb=no tests/test_di_entitlement_domains.py 2>&1 | grep -o '::test_[a-z_0-9]*' | sort | uniq -c
python mine/compare.py > old.txt 2> old.err; tail -3 old.err | cut -c1-200
cp keep/*.py $S/
echo "== compared"; cat new.txt | grep PIN; diff old.txt new.txt && echo "old and new agree on $(wc -l < new.txt) lines"
python mine/faults.py
