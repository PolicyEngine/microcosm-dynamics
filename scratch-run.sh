export PYTHONPATH=$PWD/src PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
echo "=== the script's output ==="
set -u
T=tests/open_population/test_population_gate_cells.py
M=src/populace_dynamics/open_population/population_gate_cells.py
sha256sum $M $T
python -m pytest -q -p no:cacheprovider $T 2>&1 | tail -6
black --check $M $T; ruff check $M $T; black --check -l 79 $M $T; ruff check --select E,W,F,I,B,UP --ignore E501 $M $T
python mine/newborn.py
python -m pytest -q -p no:cacheprovider tests/open_population 2>&1 | tail -4
git status --short | head
