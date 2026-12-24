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
set -u
stamp() { echo "== $1 at $SECONDS s"; }
cp mine/conftest_shim.py tests/conftest.py
export PYTHONPATH="$PWD/src:$PWD/scripts"
sha256sum scripts/joined_run_invented/opening.py scripts/joined_run_invented/steps.py scripts/joined_run_invented/history.py tests/test_joined_run_loop.py
stamp "seeds"
timeout 200 python mine/survey.py 30 | grep -v "^20" 
stamp "faults"
timeout 850 python mine/faults.py | cut -c1-260
stamp "end"
