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
o=$PWD/../out; mkdir -p $o
ours="src/populace_dynamics/mortality_ses/earnings_*.py tests/mortality_ses/test_earnings_*.py"
sha256sum $ours | cut -c 1-16,65-130
python -m black --check $ours 2>&1 | tail -3
python -m ruff check --no-cache $ours | tail -3
awk 'length > 79' $ours | wc -l
cp -r . ../copy
( timeout 660 python -m pytest tests/mortality_ses -q -p no:warnings -p no:cacheprovider -o tmp_path_retention_policy=none --durations=3 2>&1 ) > $o/tests.txt; grep -E "^FAILED|^ERROR| passed| failed" $o/tests.txt | head -20; tail -5 $o/tests.txt
export PYTHONWARNINGS=ignore
part() { name=$1; most=$2; shift 2; ( timeout $most python "$@" 2>&1; echo "code $?" ) > $o/$name.txt; echo "##### $name"; tail -c ${KEEP:-1900} $o/$name.txt; }
( cd ../copy; export PYTHONPATH=$PWD/src:$PWD/mine; part halfway 150 mine/halfway.py )
export PYTHONPATH=$PWD/src:$PWD/mine
part second 150 mine/two_kinds.py second 5000 100
part first 150 mine/two_kinds.py first 600000 100
