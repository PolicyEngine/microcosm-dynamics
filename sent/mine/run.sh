echo "--- versions"; python --version; python -c "import numpy, pandas, pytest, hypothesis; print(numpy.__version__, pandas.__version__, pytest.__version__, hypothesis.__version__)"
T="tests/from_2024"; S="src/populace_dynamics/from_2024"; bad=0
echo "--- lint"
black --line-length 79 --check $S $T; r=$?; echo "black exit $r"; [ $r = 0 ] || bad=1
ruff check --no-cache --isolated --select E,W,F,I,B,UP --ignore E501 --line-length 79 --config 'lint.isort.known-first-party=["populace_dynamics"]' $S $T; r=$?; echo "ruff exit $r"; [ $r = 0 ] || bad=1
echo "--- tests"
python -m pytest $T -q -p no:cacheprovider --tb=short --durations=5; r=$?; echo "pytest exit $r"; [ $r = 0 ] || bad=1
echo "--- example"
python mine/example.py; r=$?; echo "example exit $r"; [ $r = 0 ] || bad=1
echo "--- faults"
python mine/faults.py; r=$?; echo "faults exit $r"; [ $r = 0 ] || bad=1
echo "--- hashes"; sha256sum $S/*.py $T/*.py
exit $bad
