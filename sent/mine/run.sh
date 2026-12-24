set -u
stamp() { echo "== $1 at $SECONDS s"; }
cp mine/conftest_shim.py tests/conftest.py
export PYTHONPATH="$PWD/src:$PWD/scripts"
stamp "the new tests"
timeout 400 python -m pytest tests/test_joined_run_loop.py -q -p no:cacheprovider --tb=short -rs --durations=6 2>&1 | tail -90
stamp "seeds"
timeout 100 python mine/survey.py 10
stamp "faults"
timeout 850 python mine/faults.py
stamp "end"
