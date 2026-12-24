T="tests/from_2024"; S="src/populace_dynamics/from_2024"; bad=0
note() { echo "$1 exit $2"; [ "$2" = 0 ] || bad=1; }
echo "--- hashes"; sha256sum $S/*.py $T/*.py
echo "--- lint"
black --line-length 79 --check $S/widowing.py $T; note black $?
ruff check --no-cache --isolated --select E,W,F,I,B,UP --ignore E501 --line-length 79 --config 'lint.isort.known-first-party=["populace_dynamics"]' $S/widowing.py $T; note ruff $?
python mine/same.py mine/old_code.py $S/widowing.py; note same $?
echo "--- tests"
python -m pytest $T -q -p no:cacheprovider --tb=short; note tests $?
echo "--- faults that the old tests let through"
timeout 300 python mine/missed.py; note missed $?
echo "--- the 38 faults"
timeout 600 python mine/faults.py; note faults $?
echo "--- another program from the law"
(cd mine && timeout 240 python big.py); note big $?
(cd mine && timeout 120 python fuzz.py); note fuzz $?
echo "--- hashes"; sha256sum $S/widowing.py $T/*.py
exit $bad
