export PYTHONPATH=$PWD/src PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
echo "=== the script's output ==="
F="tests/known_answers"
echo "== format"
black --check -l 79 $F; echo "black $?"
ruff check --select E,W,F,I,B,UP --ignore E501 $F; echo "ruff $?"
echo "== the new tests"
python -m pytest $F -q -rfEX --tb=short --durations=4 -p no:cacheprovider 2>&1 | cut -c1-300 | tail -45
echo "== the expected failures, with their numbers"
python -m pytest $F -q --runxfail --tb=no -rf -p no:cacheprovider 2>&1 | grep "^FAILED" | sed -E 's/^FAILED .*\[([^]]*)\] - /\1 /; s/AssertionError: assert//' | cut -c1-260
echo "== every number of some checks"
python mine/numbers.py 2.3c 3.2b 3.3a 3.6b 3.10b 6.6b | cut -c1-2600 | head -40
echo "== faults and trial repairs"
timeout 900 python mine/trials.py; echo "trials $?"
