export PYTHONPATH=$PWD/src PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
echo "=== the script's output ==="
set -u
MODULE=src/populace_dynamics/insured_awards.py
TESTS=tests/test_insured_awards.py
BEFORE=mine/before/test_insured_awards.py
sha256sum $MODULE $TESTS $BEFORE
cp $MODULE mine/clean.py
echo "--- 1. the final tests"
timeout 200 python -m pytest -q -p no:cacheprovider $TESTS 2>&1 | tail -20
echo "--- 2. format and lint"
black --check -l 79 $MODULE $TESTS
ruff check --select E,W,F,I,B,UP --ignore E501 $MODULE $TESTS
echo "--- 3. own tests from the brief and the law"
MANY=600 timeout 240 python -m pytest -q -s -p no:cacheprovider --tb=short --durations=4 mine/test_own.py 2>&1 | tail -40
echo "--- 4. own faults against the tests as they were"
timeout 200 python mine/own_faults.py $BEFORE
echo "--- 5. own faults against the final tests"
timeout 200 python mine/own_faults.py $TESTS
echo "--- 6. the first faults against the final tests"
timeout 300 python mine/first_faults.py
cmp mine/clean.py $MODULE && echo "module as before"
echo "--- 7. the 200 careers"
timeout 60 python mine/careers.py
echo "--- 8. the test files of the modules that it calls"
for f in tests/test_m6_engine_di_entitlement.py tests/test_track_b_insured_status_qc.py tests/test_track_b_insured_status.py; do
  timeout 100 python -m pytest -q -p no:cacheprovider $f 2>&1 | tail -1
done
