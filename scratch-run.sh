export PYTHONPATH=$PWD/src PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
echo "=== the script's output ==="
set -u -o pipefail
T=tests/open_population/test_population_gate_cells.py
M=src/populace_dynamics/open_population/population_gate_cells.py
bad=0
part() { echo "--- $1: exit $2"; if [ "$2" != 0 ]; then bad=1; fi; }
sha256sum $M $T
python -m pytest -q -p no:cacheprovider $T 2>&1 | tail -6; part "the piece's tests" $?
black --check -l 79 $M $T; part "Black at 79" $?
ruff check --select E,W,F,I,B,UP --ignore E501 $M $T; part "Ruff as asked" $?
black --check $M $T && ruff check $M $T; part "the project's own settings" $?
python mine/newborn.py; part "what the older birth step leaves" $?
timeout 300 python -m pytest -q -p no:cacheprovider tests/open_population 2>&1 | tail -4; part "the whole folder" $?
python mine/faults.py > /tmp/faults.txt; code=$?
cat /tmp/faults.txt
if grep -qE '^(MISSED|SURVIVED|NOT PLACED|no time)' /tmp/faults.txt; then code=1; fi
echo "caught: $(grep -c '^CAUGHT' /tmp/faults.txt) of the brief's five, $(grep -c '^caught' /tmp/faults.txt) others"
part "the faults" $code
git status --short | head
test -z "$(git status --short)"; part "a clean tree" $?
echo "all parts: $bad"
exit $bad
