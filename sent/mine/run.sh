S="src/populace_dynamics/from_2024"; T="tests/from_2024"; bad=0
python --version; python -c "import numpy, pandas, pytest; print(numpy.__version__, pandas.__version__, pytest.__version__)"
echo "--- lint"
black --line-length 79 --check $S $T; r=$?; echo "black exit $r"; [ $r = 0 ] || bad=1
ruff check --no-cache --isolated --select E,W,F,I,B,UP --ignore E501 --line-length 79 --config 'lint.isort.known-first-party=["populace_dynamics"]' $S $T; r=$?; echo "ruff exit $r"; [ $r = 0 ] || bad=1
echo "--- tests"
python -m pytest $T -q -p no:cacheprovider --tb=short -W error::FutureWarning --durations=3; r=$?; echo "pytest exit $r"; [ $r = 0 ] || bad=1
echo "--- another program with the same rules, and the time"
timeout 300 python mine/compare.py; r=$?; echo "compare exit $r"; [ $r = 0 ] || bad=1
echo "--- through the project's loop, with this module and with the by-row program"
for s in f1_eight f2_edges; do
  for p in module by_row; do python mine/loop.py $s.py $p | grep -vE "^[0-9.]+ s$" > $s-$p.txt; r=${PIPESTATUS[0]}; echo "$s $p exit $r, $(wc -l < $s-$p.txt) lines"; [ $r = 0 ] || bad=1; done
  cmp $s-module.txt $s-by_row.txt && echo "$s: the same" || bad=1
done
cat f1_eight-module.txt
echo "--- faults"
timeout 700 python mine/faults.py; r=$?; echo "faults exit $r"; [ $r = 0 ] || bad=1
echo "--- hashes"; sha256sum $S/in_payment.py $T/*.py
exit $bad
