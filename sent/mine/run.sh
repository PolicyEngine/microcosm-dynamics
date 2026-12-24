set -u
stamp() { echo "== $1 at $SECONDS s"; }
cp mine/conftest_shim.py tests/conftest.py
export PYTHONPATH="$PWD/src:$PWD/scripts"
sha256sum scripts/joined_run_invented/opening.py scripts/joined_run_invented/steps.py scripts/joined_run_invented/history.py tests/test_joined_run_loop.py
stamp "seeds"
timeout 200 python mine/survey.py 30 | grep -v "^20" 
stamp "faults"
timeout 850 python mine/faults.py | cut -c1-260
stamp "end"
