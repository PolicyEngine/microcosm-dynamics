export PYTHONPATH=$PWD/src PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
echo "=== the script's output ==="
code=0
M=src/populace_dynamics/older_earnings.py
T=tests/test_older_earnings.py
echo "== format"; black --check -l 79 $M $T || { code=1; black --diff -q -l 79 $M $T; }
ruff check --select E,W,F,I,B,UP --ignore E501 $M $T || code=1
echo "== the new tests"; python -m pytest -q -p no:cacheprovider --tb=short -W error::FutureWarning $T || code=1
echo "== the minimizer against Newton's method"; PYTHONPATH=$PWD/src:$PWD python mine/newton.py || code=1
echo "== faults"; python mine/plant.py || code=1
echo "== all done, code $code"; exit $code
