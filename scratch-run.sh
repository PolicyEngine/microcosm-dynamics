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
sha256sum src/populace_dynamics/from_2024/widowing.py tests/from_2024/test_widowing.py
echo "--- the piece's tests"; python -m pytest tests/from_2024/test_widowing.py -q -p no:cacheprovider --tb=short; echo "pytest exit $?"
(cd mine && timeout 480 python big.py); echo "big exit $?"
echo "--- more faults"; timeout 420 python mine/mine_faults.py; echo "faults exit $?"
