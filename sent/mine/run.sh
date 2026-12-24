set -u
stamp() { echo "== $1 at $SECONDS s"; }
export PYTHONPATH="$PWD/src:$PWD/scripts"
sha256sum scripts/joined_run_invented/* tests/*.py
ls tests
timeout 1000 python -m pytest tests/test_joined_run_invented.py tests/test_joined_run_loop.py -q --tb=short -p no:cacheprovider --durations=12 > tests.txt 2>&1 &
tests=$!
timeout 1080 python -u mine/faults.py > faults.txt 2>&1 &
faults=$!
stamp "run.py"
timeout 200 python scripts/joined_run_invented/run.py > run.txt 2>&1; echo "exit $?"
grep -E "^INVENTED|Every check|^All:" run.txt
stamp "seeds"
timeout 250 python mine/survey.py 30 2>&1 | cut -c1-400
stamp "the whole book"
timeout 400 python mine/probe.py 2>&1 | cut -c1-600
stamp "Black and Ruff"
black --line-length 79 --check scripts/joined_run_invented tests 2>&1 | tail -2
ruff check --no-cache --isolated --select E,W,F,I,B,UP --ignore E501 --line-length 79 --config 'lint.isort.known-first-party=["populace_dynamics"]' scripts/joined_run_invented tests | tail -3
wait $tests; code=$?
stamp "both test files, exit $code"
grep -E "^(FAILED|ERROR|E  )" tests.txt | cut -c1-300 | head -60
tail -18 tests.txt | cut -c1-200
wait $faults
stamp "faults"
cut -c1-260 faults.txt
stamp "end"
exit $code
