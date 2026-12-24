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
sha256sum src/populace_dynamics/mortality_ses/earnings_*.py mine/third.py
o=..
part() { name=$1; shift; ( timeout 960 python "$@"; echo "code $?" ) > $o/$name.txt 2>&1; }
cp -r . ../copy
( cd ../copy; export PYTHONPATH=$PWD/src:$PWD/mine; part planted mine/planted.py; part drawn mine/engine_part.py drawn 620000 420 ) &
( part cases mine/named_cases.py; part crowd mine/crowds.py 1126 1127 60 1; part disability mine/disability_part.py 2035 9; part more mine/disability_part.py 2035 45 short; part crowds mine/crowds.py 5000 8000 480 1 ) &
part prints2 mine/compare_prints.py 200000 206000 900 1 &
part prints mine/compare_prints.py 100000 106000 900 1 &
wait
show() { echo "##### $1"; tail -c $2 $o/$1.txt; }
show cases 2600; show crowd 900; show more 1700
echo "##### disability"; grep -v "^random print" $o/disability.txt | tail -c 2500
show drawn 900; show crowds 1300
echo "##### planted"; grep -v "refuses rates" $o/planted.txt | cut -c 1-105 | grep -v 'prints that differ: 0 of' 
for f in prints prints2; do echo "##### $f"; head -c 1300 $o/$f.txt; echo ...; sed -n '/^kinds/,$p' $o/$f.txt | cut -c 1-150; grep "^other" $o/$f.txt | grep -v " 0$" | cut -c 16-; done
