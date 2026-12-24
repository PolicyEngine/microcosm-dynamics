S="src/populace_dynamics/from_2024"; T="tests/from_2024"; bad=0
export PYTHONPATH="$PYTHONPATH:$PWD/mine"
said() { echo "$1 exit $2"; [ "$2" = 0 ] || bad=1; }
echo "--- hashes"; sha256sum $S/in_payment.py $T/*.py mine/ran.py
echo "--- lint"
black --line-length 79 --check $S/in_payment.py $T/test_in_payment.py; said black $?
ruff check --no-cache --isolated --select E,W,F,I,B,UP --ignore E501 --line-length 79 --config 'lint.isort.known-first-party=["populace_dynamics"]' $S/in_payment.py $T/test_in_payment.py; said ruff $?
echo "--- only docstrings differ from the module of the last run"
python mine/same_code.py mine/ran.py $S/in_payment.py; said "same code" $?
echo "--- the tests, a warning is a failure"
python -W error -m pytest $T -q -p no:cacheprovider --tb=short -W error; said tests $?
echo "--- cases by hand and drawn homes"
timeout 400 python -W error mine/compare.py quick; said compare $?
echo "all as expected: $([ $bad = 0 ] && echo yes || echo no)"
exit $bad
