T="tests/from_2024"; S="src/populace_dynamics/from_2024"; bad=0
echo "--- versions"; python --version; python -c "import numpy, pandas, pytest; print(numpy.__version__, pandas.__version__, pytest.__version__)"
echo "--- lint"
black --line-length 79 --check $S $T; r=$?; echo "black exit $r"; [ $r = 0 ] || bad=1
ruff check --no-cache --isolated --select E,W,F,I,B,UP --ignore E501 --line-length 79 --config 'lint.isort.known-first-party=["populace_dynamics"]' $S $T; r=$?; echo "ruff exit $r"; [ $r = 0 ] || bad=1
echo "--- hashes"; sha256sum $S/*.py $T/*.py
echo "--- tests"
python -m pytest $T -q -p no:cacheprovider --tb=short; r=$?; echo "pytest exit $r"; [ $r = 0 ] || bad=1
echo "--- faults"
timeout 540 python mine/faults.py > faults.txt; r=$?; echo "faults exit $r"; [ $r = 0 ] || bad=1
grep -c "^ok" faults.txt; grep -v "^ok" faults.txt; grep -E "missing flag|spouse of 6|control" faults.txt
echo "--- the worked example, with the modules for payments and widowing as they stand"
sha256sum mine/in_payment.py mine/widowing.py; cp mine/in_payment.py mine/widowing.py $S/
python -m pytest $T/test_worked_example.py -q -p no:cacheprovider --tb=short -rs; r=$?; echo "pytest exit $r"; [ $r = 0 ] || bad=1
echo "--- 100,000 households through all steps"
timeout 400 python -W ignore mine/big.py 100000 all | grep -v "^- \|^  [a-z(]"; r=${PIPESTATUS[0]}; echo "big exit $r"; [ $r = 0 ] || bad=1
exit $bad
