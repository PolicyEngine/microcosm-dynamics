export PYTHONPATH=$PWD/src:$PWD
S=src/populace_dynamics/open_population
M="$S/birth_gate_cells.py $S/population_gate_cells.py"
TT=tests/open_population
T="$TT/test_birth_gate_cells.py $TT/test_population_gate_cells.py"
black -q --diff -l 79 $M $T | head -80
black -q --check -l 79 $M $T && echo "black clean"
ruff check --select E,W,F,I,B,UP --ignore E501 $M $T | tail -20
for t in $T; do echo "== $t"; python -m pytest -q -p no:cacheprovider --tb=short $t 2>&1 | tail -45 | cut -c1-200; done
mkdir -p new; cp $M new/
for f in $M; do cp old/$f $f; done
for t in $T; do echo "== new tests on the old code: $t"
python -m pytest -q -p no:cacheprovider --tb=line $t 2>&1 | grep -E "^FAILED|passed|failed" | cut -c1-170; done
