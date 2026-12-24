T="tests/from_2024"; S="src/populace_dynamics/from_2024"; bad=0
echo "--- versions"; python --version; python -c "import numpy, pandas, pytest; print(numpy.__version__, pandas.__version__, pytest.__version__)"
echo "--- lint"
black --line-length 79 --check $S $T; r=$?; echo "black exit $r"; [ $r = 0 ] || bad=1
ruff check --no-cache --isolated --select E,W,F,I,B,UP --ignore E501 --line-length 79 --config 'lint.isort.known-first-party=["populace_dynamics"]' $S $T; r=$?; echo "ruff exit $r"; [ $r = 0 ] || bad=1
echo "--- tests"
python -m pytest $T -q -p no:cacheprovider --tb=short -rs --durations=6; r=$?; echo "pytest exit $r"; [ $r = 0 ] || bad=1
echo "--- 100,000 households"
timeout 480 python mine/big.py 100000; r=$?; echo "big exit $r"; [ $r = 0 ] || bad=1
echo "--- faults"
timeout 540 python mine/faults.py; r=$?; echo "faults exit $r"; [ $r = 0 ] || bad=1
echo "--- hashes"; sha256sum $S/*.py $T/*.py
exit $bad
