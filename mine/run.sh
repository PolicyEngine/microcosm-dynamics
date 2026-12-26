set -u
P=src/populace_dynamics/open_population
T=tests/open_population
FILES="$P/immigrant_families.py $P/immigration_gate_cells.py $T/test_immigrant_families.py $T/test_immigration_gate_cells.py"
one() { python -m pytest -q -p no:cacheprovider --tb=short --durations=2 "$@" 2>&1 | tail -25 | cut -c1-170; }
echo "== black and ruff"
black -q --check -l 79 $FILES; echo "black $?"
ruff check --select E,W,F,I,B,UP --ignore E501 $FILES | tail -5
echo "== final code"
for f in immigration_gate_cells immigrant_families entry_ages; do one $T/test_$f.py; done
echo "== each draft without the other's files"
mkdir -p keep
mv $P/immigrant_families.py $T/test_immigrant_families.py keep/
one -rs $T/test_immigration_gate_cells.py $T/test_entry_ages.py
mv keep/immigrant_families.py $P/; mv keep/test_immigrant_families.py $T/
mv $P/immigration_gate_cells.py $T/test_immigration_gate_cells.py keep/
one -rs $T/test_immigrant_families.py $T/test_entry_ages.py
mv keep/immigration_gate_cells.py $P/; mv keep/test_immigration_gate_cells.py $T/
echo "== planted faults"
python mine/faults.py
git status --short | head
