S="src/populace_dynamics/from_2024"; T="tests/from_2024"; bad=0
say() { echo "exit $1"; [ "$1" = 0 ] || bad=1; }
sha256sum $S/*.py mine/in_payment.py mine/widowing.py | cut -c1-12,65-
cp mine/in_payment.py mine/widowing.py $S/
echo "--- as it stands: the invented file"; timeout 100 python mine/invented.py 2000; say $?
echo "--- as it stands: two orders"; timeout 60 python mine/mixed.py; say $?
echo "--- as it stands: 100,000 households"; timeout 400 python -W ignore mine/big.py 100000 all | grep -v "^- \|^  [a-z(]" | head -30; say ${PIPESTATUS[0]}
echo "--- with the proposed changes"; python mine/fix.py; say $?
black --line-length 79 --check $S/runner.py $S/start_invented.py $T; say $?
ruff check --no-cache --isolated --select E,W,F,I,B,UP --ignore E501 --line-length 79 --config 'lint.isort.known-first-party=["populace_dynamics"]' $S/runner.py $S/start_invented.py $T; say $?
awk 'length > 79 {print FILENAME":"FNR": "$0}' $S/*.py $T/*.py
timeout 300 python -m pytest $T -q -p no:cacheprovider --tb=short -rs; say $?
export SEED=424242
echo "--- other households"; timeout 200 python mine/drawn.py 1500; say $?
timeout 200 python mine/orders.py 400; say $?
timeout 60 python mine/run_ten.py; say $?
timeout 200 python mine/fuzz.py 6000; say $?
echo "--- my faults, with the proposed changes"; timeout 420 python mine/faults.py; say $?
exit $bad
