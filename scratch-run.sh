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
mkdir -p mine/out mine/tmp
export TMPDIR=$PWD/mine/tmp TOP=$PWD
show() { ( flock 9; echo "##### $1, exit $2, after $SECONDS seconds"; cut -c1-420 "$3" | tail -$4 ) 9> $TOP/mine/lock; }
style() { black --line-length 79 --check scripts tests; echo "black exit $?"; ruff check --no-cache --isolated --select E,W,F,I,B,UP --ignore E501 --line-length 79 --config 'lint.isort.known-first-party=["populace_dynamics"]' scripts tests; echo "ruff exit $?"; }
style > mine/out/0.txt 2>&1; show style 0 mine/out/0.txt 9
(timeout 1100 python -m pytest -q -p no:cacheprovider --durations=15 -rf tests > mine/out/1.txt 2>&1; show "the tests" $? mine/out/1.txt 40) &
(timeout 1100 python mine/drawn.py mine/old/scripts scripts tests 20261224 1200 2 900 > mine/out/2.txt 2>&1; show "drawn books" $? mine/out/2.txt 110) &
(timeout 1100 python mine/faults.py 2 > mine/out/3.txt 2>&1; show "faults" $? mine/out/3.txt 40) &
wait
