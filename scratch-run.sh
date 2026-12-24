export PYTHONPATH=$PWD/src PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
echo "=== the script's output ==="
F="tests/known_answers"
python --version; black --version | head -1; ruff --version
echo "== format"
black --check -l 79 $F; echo "black $?"
ruff check --select E,W,F,I,B,UP --ignore E501 $F; echo "ruff $?"
echo "== the new tests"
python -m pytest $F -q -rfEX --tb=short --durations=6 -p no:cacheprovider 2>&1 | cut -c1-420 | tail -70
echo "== the expected failures, with their numbers"
python -m pytest $F -q --runxfail --tb=line -p no:cacheprovider 2>&1 | grep -E "Error|Unsupported|passed|failed" | cut -c1-330 | head -45
echo "== faults and trial repairs"
timeout 700 python mine/trials.py; echo "trials $?"
