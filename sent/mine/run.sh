set -u
stamp() { echo "== $1 at $SECONDS s"; }
export PYTHONPATH="$PWD/src:$PWD/scripts:$PWD/tests"
sha256sum scripts/joined_run_invented/* tests/test_joined_run*.py
timeout 1000 python -m pytest tests/test_joined_run_invented.py tests/test_joined_run_loop.py -q --tb=short -p no:cacheprovider --durations=6 > tests.txt 2>&1 &
tests=$!
timeout 800 python -u mine/faults.py > faults.txt 2>&1 &
faults=$!
stamp "run.py"
timeout 240 python scripts/joined_run_invented/run.py > run.txt 2>&1; echo "exit $?"
grep -E "^INVENTED|Every check|^All:" run.txt
stamp "seeds"
timeout 420 python mine/survey.py 30 2>&1 | cut -c1-260 | grep -v "^20[23]"
stamp "Black and Ruff"
black --line-length 79 --check scripts/joined_run_invented tests/test_joined_run*.py 2>&1 | tail -1
ruff check --no-cache --isolated --select E,W,F,I,B,UP --ignore E501 --line-length 79 --config 'lint.isort.known-first-party=["populace_dynamics"]' scripts/joined_run_invented tests/test_joined_run*.py | tail -3
wait $faults
stamp "faults"
grep -E "^(OK|MISS|faults|Trace|[A-Za-z]*Error)" faults.txt | cut -c1-150
timeout 250 python -u mine/own.py > own.txt 2>&1
stamp "the new tests on the files before, and on planted faults"
cut -c1-220 own.txt
timeout 300 python -u mine/mutants.py > mutants.txt 2>&1
stamp "other code and other rates"
cut -c1-200 mutants.txt
wait $tests; code=$?
stamp "both test files, exit $code"
grep -E "^(FAILED|ERROR|E  )" tests.txt | cut -c1-300 | head -40
tail -9 tests.txt | cut -c1-200
stamp "end"
exit $code
