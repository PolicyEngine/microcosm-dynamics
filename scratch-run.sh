export PYTHONPATH=$PWD/src PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
echo "=== the script's output ==="
code=0
M=src/populace_dynamics/older_earnings.py
T=tests/test_older_earnings.py
echo "== format"; black --check -l 79 $M $T || { code=1; black --diff -q -l 79 $M $T; }
ruff check --select E,W,F,I,B,UP --ignore E501 $M $T || code=1
echo "== the new tests"; python -m pytest -q -p no:cacheprovider --tb=short -W error::FutureWarning --durations=4 $T || code=1
echo "== the minimizer against Newton's method"; PYTHONPATH=$PWD/src:$PWD python mine/newton.py || code=1
echo "== the old comparison, with a FutureWarning as an error"
cp mine/old/test_older_earnings_old.py tests/test_older_earnings_old.py
python -m pytest -q -p no:cacheprovider --tb=line -W error::FutureWarning -k scikit tests/test_older_earnings_old.py | tail -5 | cut -c1-300
echo "== faults"; python mine/plant.py || code=1
echo "== the called modules"; python -m pytest -q -p no:cacheprovider --tb=short tests/test_m6_earnings_domain.py tests/test_m6_engine_forward_earnings.py tests/test_m6_engine_correlated_refresh.py tests/test_m6_engine_steps.py tests/test_track_b_replay.py | tail -15
[ ${PIPESTATUS[0]} = 0 ] || code=1
echo "== all done, code $code"; exit $code
