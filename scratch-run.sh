export PYTHONPATH=$PWD/src PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
echo "=== the script's output ==="
F=tests/known_answers
echo "== format"
black --check -l 79 $F 2>&1 | tail -1
ruff check --select E,W,F,I,B,UP --ignore E501 $F | tail -3
echo "== the helper's tests, mine, and mine/old on the new ones"
cp mine/test_own.py tests/test_own_mine.py
python -m pytest $F/test_feed.py tests/test_own_mine.py -q --tb=line -p no:cacheprovider 2>&1 | tail -6 | cut -c1-260
echo "== gaps"
timeout 500 python -u mine/plant.py 2>&1 | cut -c1-600
echo "== as the project runs them"
timeout 600 python -m pytest $F -q --tb=short --durations=3 -p no:cacheprovider 2>&1 | tail -12 | cut -c1-240
echo "== causes"
timeout 500 python mine/causes.py 212 2>&1 | sed -n '/^##/,$p' | head -c 11600
