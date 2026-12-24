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
export PYTHONPATH="$PWD/src:$PWD/scripts"
sha256sum scripts/joined_run_invented/{README.md,opening.py,steps.py,history.py} tests/test_joined_run_loop.py
timeout 1120 python -u mine/mutants.py > mutants.txt 2>&1 &
mutants=$!
stamp "facts"
timeout 700 python -u mine/facts.py 20 > facts.txt 2>&1; echo "exit $?"
cut -c1-700 facts.txt
stamp "changed programs"
wait $mutants; code=$?
cut -c1-260 mutants.txt
stamp "end, exit $code"
exit $code
