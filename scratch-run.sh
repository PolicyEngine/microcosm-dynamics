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
