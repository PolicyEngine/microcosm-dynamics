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
