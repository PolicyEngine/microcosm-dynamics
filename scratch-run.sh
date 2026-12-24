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
