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
# All tests, the eleven families before and after, small drawn books, and one planted fault at a time.
date -u
mkdir -p old/joined_run_invented
cp mine/before/*.py old/joined_run_invented/
timeout 600 python -m pytest tests/test_joined_run_invented.py -q --tb=short -p no:cacheprovider --durations=6 > tests.txt 2>&1 &
(timeout 400 python mine/one.py old old; timeout 400 python scripts/joined_run_invented/run.py; echo "run exit $?") > old.txt 2>&1 &
timeout 400 python mine/one.py scripts new > new.txt 2>&1 &
timeout 450 python mine/drawn.py > drawn.txt 2>&1 &
wait
echo "--- all tests"
grep -E "^(FAILED|ERROR|E  )" tests.txt | cut -c1-200 | head -40
tail -9 tests.txt
echo "--- before and after"
cat new.txt | tail -3
timeout 60 python mine/tables.py 2>&1 | tail -40
echo "--- the program"
grep -vE "^ +[0-9]+ +(changed|today)" old.txt | cut -c1-160
grep -E "^ +(91|111) " old.txt | cut -c1-200
echo "--- drawn books"
tail -5 drawn.txt | cut -c1-1200
echo "--- Black and Ruff"
black --line-length 79 --check scripts/joined_run_invented tests/test_joined_run_invented.py 2>&1 | tail -2
ruff check --no-cache --isolated --select E,W,F,I,B,UP --ignore E501 --line-length 79 --config 'lint.isort.known-first-party=["populace_dynamics"]' scripts/joined_run_invented tests/test_joined_run_invented.py | tail -3
date -u
echo "--- faults"
timeout 660 python -u mine/faults.py 2>&1 | cut -c1-190
date -u
