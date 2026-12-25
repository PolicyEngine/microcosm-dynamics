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
part() { name=$1; most=$2; shift 2; ( timeout $most python "$@" 2>&1; echo "code $?" ) > $o/$name.txt; echo "##### $name"; tail -c ${KEEP:-2600} $o/$name.txt; }
KEEP=9500 part corrected 60 mine/corrected.py
part first 90 mine/two_kinds.py first 400000 40
part second 90 mine/two_kinds.py second 0 40
part crowds1 100 mine/crowds2.py first 20000 40
part crowds2 100 mine/crowds2.py second 0 40
part engine 200 mine/engine3.py hand 40 40
KEEP=1200 part wrong 200 mine/engine_part.py wrong
KEEP=1500 part sortings 200 mine/engine_part.py sortings
( cd ../copy; export PYTHONPATH=$PWD/src:$PWD/mine; part faults 260 mine/planted2.py 0 1 5 )
part right 420 mine/engine3.py right
