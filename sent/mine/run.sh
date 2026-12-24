set -u
stamp() { echo "== $1 at $SECONDS s"; }
export PYTHONPATH="$PWD/src:$PWD/scripts"
sha256sum scripts/joined_run_invented/{README.md,opening.py,steps.py,history.py} tests/test_joined_run_loop.py
timeout 1120 python -u mine/mutants.py > mutants.txt 2>&1 &
mutants=$!
stamp "facts"
timeout 700 python -u mine/facts.py 20 > facts.txt 2>&1; echo "exit $?"
cut -c1-700 facts.txt
stamp "changed programs"
wait $mutants; code=$?
cut -c1-260 mutants.txt
stamp "end, exit $code"
exit $code
