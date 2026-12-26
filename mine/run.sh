set -u
P=src/populace_dynamics/open_population
T=tests/open_population
FILES="$P/immigrant_families.py $P/immigration_gate_cells.py $T/test_immigrant_families.py $T/test_immigration_gate_cells.py"
echo "== final code"
for f in immigration_gate_cells immigrant_families entry_ages; do
  python -m pytest -q -p no:cacheprovider --tb=short --durations=5 $T/test_$f.py 2>&1 | tail -45 | cut -c1-200
done
echo "== black and ruff"
black -q --diff -l 79 $FILES
ruff check --select E,W,F,I,B,UP --ignore E501 $FILES | tail -30
echo "== digests, old and new"
cp old/$P/immigration_gate_cells.py $P/old_cells.py
PYTHONPATH=src:$T python mine/digests.py
rm $P/old_cells.py
echo "== new tests on the old code"
mkdir -p keep; cp $P/immigrant_families.py $P/immigration_gate_cells.py keep/
cp old/$P/immigrant_families.py old/$P/immigration_gate_cells.py $P/
python -m pytest -q -p no:cacheprovider --tb=no -rf $T/test_immigration_gate_cells.py $T/test_immigrant_families.py 2>&1 | grep -E "^FAILED|passed|failed" | cut -c1-190
