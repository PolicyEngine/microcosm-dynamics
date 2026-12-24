S="src/populace_dynamics/from_2024"; T="tests/from_2024"
ls $S $T
echo "--- without the module"
python -m pytest $T -q -p no:cacheprovider --tb=line 2>&1 | tail -n 6
echo "--- with a stand-in that only raises amounts"
cp mine/stub.py $S/in_payment.py
python -m pytest $T -q -p no:cacheprovider --tb=line -rA 2>&1 | grep -E "^(PASSED|FAILED|ERROR)|passed|failed" | cut -c1-150
exit 0
