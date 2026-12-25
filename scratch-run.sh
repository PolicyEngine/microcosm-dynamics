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
export PYTHONPATH=$PWD/src:$PWD/mine PYTHONWARNINGS=ignore
o=$PWD/../out; mkdir -p $o
sha256sum src/populace_dynamics/mortality_ses/earnings_*.py mine/fourth.py | cut -c 1-16,65-130
cp -r . ../copy
part() { name=$1; most=$2; shift 2; ( timeout $most python "$@" 2>&1; echo "code $?" ) > $o/$name.txt; echo "##### $name"; tail -c ${KEEP:-2300} $o/$name.txt; }
KEEP=9500 part corrected 90 mine/corrected.py
KEEP=700 part wrong3 40 mine/wrong3.py
part first 260 mine/two_kinds.py first 400000 190
part second 320 mine/two_kinds.py second 0 240
part crowds1 180 mine/crowds2.py first 20000 110
part crowds2 180 mine/crowds2.py second 0 110
part engine 220 mine/engine3.py hand 50 60
( cd ../copy; export PYTHONPATH=$PWD/src:$PWD/mine; KEEP=4000 part faults 240 mine/planted2.py 0 1 2 3 5 )
