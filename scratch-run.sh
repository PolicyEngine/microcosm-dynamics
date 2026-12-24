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
date -u
timeout 400 python mine/compare.py 30000 6000 270 > compare.txt 2>&1 &
timeout 420 python -u mine/faults.py earlier > earlier.txt 2>&1 &
wait
echo "--- drawn books, with parents in either order, more small children, and amounts one by one"
tail -32 compare.txt | cut -c1-500
echo "--- faults that no test catches: a family for each"
timeout 60 python mine/survivors.py 2>&1 | tail -8 | cut -c1-300
echo "--- a look before the window"
timeout 120 python mine/earlier_cases.py 2>&1 | tail -8 | cut -c1-300
cut -c1-300 earlier.txt | tail -4
date -u
echo "--- the comparison on planted faults"
timeout 420 python -u mine/teeth.py 2>&1 | cut -c1-260
date -u
