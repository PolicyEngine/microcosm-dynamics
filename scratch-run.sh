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
# Both files as they stand, then the changes to the modules one at a time, each with a temporary folder of its own.
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 TMPDIR=$(mktemp -d) PYTHONPATH=$PWD/src PYTHONDONTWRITEBYTECODE=1
black --version; ruff --version
black --check --diff tests/group_breakdowns 2>&1 | cut -c1-200 | head -80
ruff check tests/group_breakdowns 2>&1 | cut -c1-200 | head -40
python -m pytest -q -p no:cacheprovider --tb=short --durations=6 tests/group_breakdowns/test_compared_tables.py tests/group_breakdowns/test_source_groups.py | cut -c1-240 | tail -80
mkdir -p w/in w/out w/trials
ln -s "$PWD/src" w/in/src; ln -s "$PWD/data" w/in/data
cp tests/group_breakdowns/test_compared_tables.py tests/group_breakdowns/test_source_groups.py w/out/
cp mine/mutants.py mine/missed.py w/trials/
cd w/in
try() {
  python ../trials/mutants.py "$@"
  sort -n ../trials/results-$2-$3.txt | cut -c1-330
}
try 100 missed ct
try 260 missed sg
try 100 rest ct
try 80 narrow sg
try 280 rest sg
