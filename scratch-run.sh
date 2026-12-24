python - <<'EOF_KEEP' || exit 99
import os, shutil, subprocess
keep = set(open("sent/keep.txt").read().split("\n"))
every = [p for p in subprocess.run(["git", "ls-files", "-z"], capture_output=True, text=True, check=True).stdout.split("\0") if p]
gone = [p for p in every if p not in keep and not p.startswith("sent/")]
for p in gone: os.remove(p)
shutil.rmtree(".git")
shutil.copytree("sent/over", ".", dirs_exist_ok=True)
if os.path.isdir("sent/mine"): shutil.move("sent/mine", "mine")
shutil.rmtree("sent")
print(len(every) - len(gone), "files kept,", len(gone), "removed")
EOF_KEEP
export PYTHONPATH=$PWD/src PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
echo "=== the script's output ==="
S="src/populace_dynamics/from_2024"; T="tests/from_2024"; bad=0
export PYTHONPATH="$PYTHONPATH:$PWD/mine"
said() { echo "$1 exit $2"; [ "$2" = "$3" ] || { echo "NOT AS EXPECTED: $1"; bad=1; }; }
python -c "import sys, numpy, pandas, pytest; print(sys.version.split()[0], numpy.__version__, pandas.__version__, pytest.__version__)"
echo "--- hashes"; sha256sum $S/in_payment.py $T/*.py mine/before.py mine/*_rules.py
echo "--- lint"
black --line-length 79 --check $S/in_payment.py $T/test_in_payment.py; said black $? 0
ruff check --no-cache --isolated --select E,W,F,I,B,UP --ignore E501 --line-length 79 --config 'lint.isort.known-first-party=["populace_dynamics"]' $S/in_payment.py $T/test_in_payment.py; said ruff $? 0
echo "--- the new tests on the module before the change: three have to fail"
cp $S/in_payment.py /tmp/now.py; cp mine/before.py $S/in_payment.py
python -m pytest $T/test_in_payment.py -q -p no:cacheprovider --tb=line -rfE; said "tests on the old module" $? 1
cp /tmp/now.py $S/in_payment.py; sha256sum $S/in_payment.py
echo "--- the tests, a warning is a failure"
python -W error -m pytest $T -q -p no:cacheprovider --tb=short -W error; said tests $? 0
echo "--- faults"
timeout 420 python mine/faults.py; said faults $? 0
echo "--- cases by hand, drawn homes, the table's rules, the widow's benefit"
timeout 300 python -W error mine/compare.py | grep -vE "^ +(filled|stops):"; said compare ${PIPESTATUS[0]} 0
echo "--- more drawn homes, and whom the change touches"
timeout 300 python -W error mine/drawn.py; said drawn $? 0
echo "--- a second program with the same rules, and the time"
timeout 120 python mine/by_row_compare.py; said "second program" $? 0
echo "--- through the project's loop"
for s in f1_eight f2_edges; do
  for p in module by_row; do python mine/loop.py $s.py $p | grep -vE "^[0-9.]+ s$" > $s-$p.txt; said "$s $p" ${PIPESTATUS[0]} 0; done
  cmp $s-module.txt $s-by_row.txt && echo "$s: the same, $(wc -l < $s-module.txt) lines" || bad=1
done
echo "--- hashes at the end"; sha256sum $S/in_payment.py $T/test_in_payment.py
echo "all as expected: $([ $bad = 0 ] && echo yes || echo no)"
exit $bad
