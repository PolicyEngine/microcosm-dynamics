S="src/populace_dynamics/from_2024"; T="tests/from_2024"
export PYTHONPATH="$PYTHONPATH:$PWD/mine:$PWD/$T"
sha256sum $S/in_payment.py $T/test_in_payment.py
echo "--- the small tests on the module as it is"
python -m pytest mine/test_holes.py -q -p no:cacheprovider --tb=line -rfE; echo "pytest exit $?"
echo "--- more drawn homes, and whom the change touches"
timeout 500 python -W error mine/more.py; echo "more exit $?"
echo "--- the faults that got through"
python mine/plants.py; echo "plants exit $?"
echo "--- with the change"
python mine/fix.py; sha256sum $S/in_payment.py
python -m pytest $T/test_in_payment.py mine/test_holes.py -q -p no:cacheprovider --tb=line -rfE; echo "pytest exit $?"
black --line-length 79 --check $S/in_payment.py; echo "black exit $?"
exit 0
