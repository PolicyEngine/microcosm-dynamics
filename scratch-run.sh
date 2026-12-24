export PYTHONPATH=$PWD/src PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
echo "=== the script's output ==="
set -u
MODULE=src/populace_dynamics/insured_awards.py
TESTS=tests/test_insured_awards.py
python --version
python -c 'import numpy, pandas, pytest; print(numpy.__version__, pandas.__version__, pytest.__version__)'
echo "--- 1. the tests without the module"
mv $MODULE mine/kept.py
timeout 120 python -m pytest -q -p no:cacheprovider $TESTS 2>&1 | tail -4
mv mine/kept.py $MODULE
echo "--- 2. the tests with the module"
timeout 300 python -m pytest -q -p no:cacheprovider --durations=6 $TESTS 2>&1 | tail -40
echo "--- 3. format and lint"
black --check -l 79 $MODULE $TESTS
ruff check --select E,W,F,I,B,UP --ignore E501 $MODULE $TESTS
echo "--- 4. planted faults"
cp $MODULE mine/clean.py
timeout 480 python mine/faults.py
cp mine/clean.py $MODULE
echo "--- 5. numbers of the comparison"
timeout 120 python mine/numbers.py
echo "--- 6. the test files of the modules that it calls"
for f in tests/test_m6_engine_di_entitlement.py tests/test_track_b_insured_status_qc.py tests/test_track_b_insured_status.py; do
  timeout 330 python -m pytest -q -p no:cacheprovider $f 2>&1 | tail -3
done
