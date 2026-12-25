export PYTHONPATH=$PWD/src PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
echo "=== the script's output ==="
code=0
M=src/populace_dynamics/harness/career_change_score.py
T=tests/harness/test_career_change_score.py
black --check -l 79 $M $T || { code=1; black --diff -q -l 79 $M $T; }
ruff check --select E,W,F,I,B,UP --ignore E501 $M $T || code=1
python -m pytest -q -p no:cacheprovider --tb=short $T tests/harness/test_epuf_cells.py tests/harness/test_moments.py || code=1
echo "== all done, code $code"; exit $code
