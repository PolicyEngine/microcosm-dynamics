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
date -u
mkdir -p old/joined_run_invented
cp mine/before/*.py old/joined_run_invented/
timeout 600 python -m pytest tests/test_joined_run_invented.py -q --tb=short -p no:cacheprovider --durations=4 > tests.txt 2>&1 &
(timeout 300 python mine/one.py old old > old.txt 2>&1; timeout 300 python mine/one.py scripts new > new.txt 2>&1; timeout 60 python mine/red.py > red.txt 2>&1) &
POOL=2 timeout 400 python mine/later.py 1000 20000 300 > later.txt 2>&1 &
wait
echo "--- all tests"
grep -E "^(FAILED|ERROR|E  )" tests.txt | cut -c1-200 | head -40
tail -7 tests.txt
echo "--- the new tests on the program before this change"
cut -c1-260 red.txt | head -40
echo "--- before and after"
tail -1 old.txt | cut -c1-200; tail -1 new.txt | cut -c1-200
timeout 60 python mine/tables.py 2>&1 | grep -vE "same order True$" | cut -c1-160 | head -40
timeout 60 python mine/tables.py 2>&1 | grep -E "rows before|Error" | cut -c1-160
echo "--- months before the window, on drawn books"
cut -c1-500 later.txt | tail -26
echo "--- Black and Ruff"
black --line-length 79 --check scripts/joined_run_invented tests/test_joined_run_invented.py 2>&1 | tail -2
ruff check --no-cache --isolated --select E,W,F,I,B,UP --ignore E501 --line-length 79 --config 'lint.isort.known-first-party=["populace_dynamics"]' scripts/joined_run_invented tests/test_joined_run_invented.py | tail -3
date -u
echo "--- does that check notice faults"
timeout 150 python -u mine/teeth.py 35 2>&1 | cut -c1-330
date -u
echo "--- faults"
timeout 480 python -u mine/faults.py 2>&1 | cut -c1-230
date -u
