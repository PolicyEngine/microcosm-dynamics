export PYTHONPATH=$PWD/src PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
echo "=== the script's output ==="
set -u -o pipefail
T=tests/open_population/test_population_gate_cells.py
M=src/populace_dynamics/open_population/population_gate_cells.py
bad=0
part() { echo "--- $1: exit $2"; if [ "$2" != 0 ]; then bad=1; fi; }
sha256sum $M $T
python -m pytest -q -p no:cacheprovider $T 2>&1 | tail -6; part "the piece's tests" $?
DRAWS=300 python -m pytest -q -s -p no:cacheprovider mine/test_own.py 2>&1 | tail -30; part "the checker's own tests" $?
black --check -l 79 $M $T; part "Black at 79" $?
ruff check --select E,W,F,I,B,UP --ignore E501 $M $T; part "Ruff as asked" $?
black --check $M $T && ruff check $M $T; part "the project's own settings" $?
timeout 420 python -m pytest -q -p no:cacheprovider tests/open_population tests/test_entrant_domains.py tests/test_m6_stock_flow.py 2>&1 | tail -4; part "the folder and the called modules' tests" $?
python mine/faults.py; part "the faults" $?
git status --short | head
test -z "$(git status --short)"; part "a clean tree" $?
echo "all parts: $bad"
exit $bad
