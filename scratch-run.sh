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
nproc --all
sha256sum mine/third.py
o=..
part() { name=$1; shift; ( timeout 1000 python "$@"; echo "code $?" ) > $o/$name.txt 2>&1; }
cp -r . ../copy
( cd ../copy; export PYTHONPATH=$PWD/src:$PWD/mine; part planted mine/planted.py ) &
( part cases mine/named_cases.py; part sortings mine/engine_part.py sortings; part disability mine/disability_part.py 2035 9; part chances mine/engine_part.py chances; part crowds mine/crowds.py 1000 3000 420 1 ) &
( part drawn mine/engine_part.py drawn 610000 420; part prints2 mine/compare_prints.py 50000 53000 480 1 ) &
part prints mine/compare_prints.py 10000 14000 930 1 &
wait
show() { echo "##### $1"; tail -c $2 $o/$1.txt; }
show cases 5500; show sortings 1700; show disability 3300; show chances 900
show drawn 900; show crowds 1500; show planted 5200; head -c 2300 $o/prints.txt; echo ...; tail -c 1500 $o/prints.txt
echo "##### prints2"; head -c 420 $o/prints2.txt; echo ...; tail -c 900 $o/prints2.txt
