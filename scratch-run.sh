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
S="src/populace_dynamics/from_2024"; T="tests/from_2024"
ls $S $T
echo "--- without the module"
python -m pytest $T -q -p no:cacheprovider --tb=line 2>&1 | tail -n 6
echo "--- with a stand-in that only raises amounts"
cp mine/stub.py $S/in_payment.py
python -m pytest $T -q -p no:cacheprovider --tb=line -rA 2>&1 | grep -E "^(PASSED|FAILED|ERROR)|passed|failed" | cut -c1-150
exit 0
