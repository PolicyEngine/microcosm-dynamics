export PYTHONPATH=$PWD/src PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
echo "=== the script's output ==="
F=tests/known_answers
echo "== format"
black --check -l 79 $F 2>&1 | tail -1
ruff check --select E,W,F,I,B,UP --ignore E501 $F | tail -3
echo "== as the project runs them"
timeout 600 python -m pytest $F -q --tb=short --durations=3 -p no:cacheprovider 2>&1 | tail -6 | cut -c1-200
echo "== each expected failure under a trial repair"
timeout 800 python -u mine/turn.py 2>&1 | cut -c1-330
