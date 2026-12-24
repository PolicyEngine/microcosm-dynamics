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
note() { echo "$1 exit $2"; [ "$2" = 0 ] || bad=1; }
echo "--- hashes"; sha256sum $S/*.py $T/*.py
echo "--- lint"
black --line-length 79 --check $S/widowing.py $T; note black $?
ruff check --no-cache --isolated --select E,W,F,I,B,UP --ignore E501 --line-length 79 --config 'lint.isort.known-first-party=["populace_dynamics"]' $S/widowing.py $T; note ruff $?
python mine/same.py mine/old_code.py $S/widowing.py; note same $?
echo "--- tests"
python -m pytest $T -q -p no:cacheprovider --tb=short; note tests $?
echo "--- faults that the old tests let through"
timeout 300 python mine/missed.py; note missed $?
echo "--- the 38 faults"
timeout 600 python mine/faults.py; note faults $?
echo "--- another program from the law"
(cd mine && timeout 240 python big.py); note big $?
(cd mine && timeout 120 python fuzz.py); note fuzz $?
echo "--- hashes"; sha256sum $S/widowing.py $T/*.py
exit $bad
