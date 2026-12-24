S="src/populace_dynamics/from_2024"; T="tests/from_2024"
export PYTHONPATH="$PYTHONPATH:$PWD/mine"
python -c "import sys, numpy, pandas; print(sys.version.split()[0], numpy.__version__, pandas.__version__)"
echo "--- hashes"; sha256sum $S/in_payment.py $T/*.py mine/*_rules.py
echo "--- lint"
black --line-length 79 --check $S/in_payment.py $T/test_in_payment.py; echo "black exit $?"
ruff check --no-cache --isolated --select E,W,F,I,B,UP --ignore E501 --line-length 79 --config 'lint.isort.known-first-party=["populace_dynamics"]' $S/in_payment.py $T/test_in_payment.py; echo "ruff exit $?"
echo "--- tests, a warning is a failure"
python -W error -m pytest $T/test_in_payment.py -q -p no:cacheprovider --tb=short -W error; echo "pytest exit $?"
echo "--- comparison, a warning is a failure"
timeout 400 python -W error mine/compare.py; echo "compare exit $?"
echo "--- more faults"
timeout 600 python mine/plants.py; echo "plants exit $?"
exit 0
