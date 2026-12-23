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
python -c 'import sys, numpy, pandas; print(sys.version.split()[0], numpy.__version__, pandas.__version__, sys.platform)'
python -c 'import pyarrow; print("pyarrow", pyarrow.__version__)' 2>/dev/null || echo "no pyarrow"
echo "== black"
black -q --diff faults/show.py faults/plant.py
black -q faults/show.py faults/plant.py; echo "black $?"
ruff check --no-cache --output-format concise faults/show.py faults/plant.py; echo "ruff $?"
sha256sum faults/show.py faults/plant.py faults/faults.json
echo "== show"
SECONDS=0
python faults/show.py > mine/show.txt 2>&1; echo "exit $? after $SECONDS s"
tail -n 1 mine/show.txt
grep -vE '(accepts|refuses|answers|crashes|chains|words)$' mine/show.txt | head -20 | cut -c1-300
python mine/trial.py
echo "== every fault on the small test file"
SECONDS=0
python faults/plant.py mine/all.tsv small=mine/test_small.py > /dev/null 2>&1; echo "exit $? after $SECONDS s"
cut -f2 mine/all.tsv | sort | uniq -c
grep -w error mine/all.tsv
exit 0
