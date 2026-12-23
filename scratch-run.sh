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
# Both new test files as they stand, then the planted faults of each.
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 TMPDIR=$(mktemp -d) PYTHONPATH=$PWD/src PYTHONDONTWRITEBYTECODE=1
mkdir -p w/in w/out w/trials
ln -s "$PWD/src" w/in/src; ln -s "$PWD/data" w/in/data
cp tests/group_breakdowns/test_compared_tables.py tests/group_breakdowns/test_source_groups.py w/out/
cp mine/mutants.py mine/hand.py w/trials/
cd w/in
python -m pytest -q -p no:cacheprovider -p no:warnings --tb=line ../out | tail -n 15 | cut -c1-240
python ../trials/mutants.py 400 hand ct
python ../trials/mutants.py 480 hand sg
python ../trials/mutants.py 60 seeds ct 10
python ../trials/mutants.py 90 seeds sg 10
cd ../..
for f in $(find w -name 'results-*.txt'); do echo "== $(basename $f): $(wc -l < $f) lines"; cut -c1-200 $f; done
black -l 79 --check tests/group_breakdowns/test_compared_tables.py tests/group_breakdowns/test_source_groups.py
ruff check tests/group_breakdowns/test_compared_tables.py tests/group_breakdowns/test_source_groups.py
