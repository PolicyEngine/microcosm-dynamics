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
nproc
sha256sum src/populace_dynamics/mortality_ses/earnings_*.py mine/third.py
o=..
part() { name=$1; shift; ( timeout 1000 python "$@"; echo "code $?" ) > $o/$name.txt 2>&1; }
part cases mine/named_cases.py
( part ratios mine/engine_part.py ratios; part hand mine/engine_part.py hand ) &
( part wrong mine/engine_part.py wrong; part rates mine/engine_part.py rates ) &
( part disability mine/disability_part.py 2030 9; part drawn mine/engine_part.py drawn 600000 200 ) &
( part prints mine/compare_prints.py 0 400 260 1; part crowds mine/crowds.py 0 80 200 1 ) &
wait
cp -r . ../copy; cd ../copy; export PYTHONPATH=$PWD/src:$PWD/mine
timeout 240 python mine/planted.py 0 3 8 > $o/planted.txt 2>&1; echo "code $?" >> $o/planted.txt
show() { echo "##### $1"; tail -c $2 $o/$1.txt; }
show cases 7000; show ratios 1500; show rates 1300; show hand 1500; show wrong 3400
show disability 2800; show drawn 900; show prints 3200; show crowds 1700; show planted 1500
