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
black --line-length 79 --check scripts tests 2>&1 | tail -1
ruff check --no-cache --isolated --select E,W,F,I,B,UP --ignore E501 --line-length 79 --config 'lint.isort.known-first-party=["populace_dynamics"]' scripts tests; echo "ruff $?"
echo "== the tests"
python -B -m pytest -q -p no:cacheprovider --tb=short --durations=3 tests 2>&1 | tail -60 | cut -c1-200
echo "== the output"
python -B mine/old/scripts/joined_run_invented/run.py > mine/older.txt; echo "older $?"
python -B scripts/joined_run_invented/run.py > mine/newer.txt; echo "newer $?"
diff mine/older.txt mine/newer.txt
echo "== the rows"
python -B mine/rows.py mine/old/scripts older; python -B mine/rows.py scripts newer
for law in today changed again; do for table in paid outcomes records; do
  echo "$law $table $(sha256sum < mine/newer-$law-$table.csv | cut -c1-16) $(wc -l < mine/newer-$law-$table.csv) lines, different: $(diff mine/older-$law-$table.csv mine/newer-$law-$table.csv | grep -c '^[<>]')"
  diff mine/older-$law-$table.csv mine/newer-$law-$table.csv | head -4
done; done
echo "== the tests on the older program"
python -B mine/on_old.py 2>&1 | grep -E "^(PASSED|FAILED)|failed|exit" | sed 's/.*test_joined_run_invented.py:://' | cut -c1-150
echo "== edits"
python -B mine/edits.py 0 99
