S="src/populace_dynamics/from_2024"; T="tests/from_2024"; bad=0
say() { echo "exit $1"; [ "$1" = 0 ] || bad=1; }
sha256sum $S/*.py mine/in_payment.py mine/widowing.py | cut -c1-12,65-
echo "--- the tests as they stand"; timeout 300 python -m pytest $T -q -p no:cacheprovider --tb=short -rs; say $?
cp mine/in_payment.py mine/widowing.py $S/
echo "--- the worked example"; timeout 120 python -m pytest $T/test_worked_example.py -q -p no:cacheprovider --tb=short; say $?
echo "--- ten cases"; timeout 60 python mine/run_ten.py; say $?
echo "--- drawn households"; timeout 200 python -W error::FutureWarning mine/drawn.py 1500; say $?
echo "--- in other orders"; timeout 200 python mine/orders.py 400; say $?
echo "--- with drawn deaths"; timeout 200 python mine/seeds.py 300; say $?
echo "--- attempts to break it"; timeout 100 python mine/edges.py; say $?
echo "--- spoiled tables"; timeout 200 python mine/fuzz.py 6000; say $?
echo "--- my faults"; timeout 420 python mine/faults.py; say $?
exit $bad
