export PYTHONPATH=$PWD/src PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
echo "=== the script's output ==="
F="tests/known_answers"
echo "== format"
black --check -l 79 $F; echo "black $?"
ruff check --select E,W,F,I,B,UP --ignore E501 $F; echo "ruff $?"
echo "== the new tests"
python -m pytest $F -q -rfEX --tb=short --durations=4 -p no:cacheprovider 2>&1 | cut -c1-300 | tail -12
echo "== every number of some checks"
python mine/every_difference.py 2.3c 3.1a 3.2b 3.3a 3.6b 3.9a 3.10b 6.6b 2>&1 | cut -c1-2500 | head -60
echo "== the changed neighbors' own tests"
python -m pytest tests/cola_track_a/test_assembly.py -q -p no:cacheprovider 2>&1 | tail -3
