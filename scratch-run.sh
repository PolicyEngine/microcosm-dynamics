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
# The new tests against a program that has their names and none of the new rules.
date -u
python -m pytest tests/test_joined_run_invented.py -q --tb=line -p no:cacheprovider --durations=8 > red.txt 2>&1
echo "pytest exit $?"
echo "--- passed and failed"
tail -1 red.txt
grep -E "^E  |^/.*: (Assertion|Value|System|Attribute|Type|Key)|DID NOT" red.txt | sed "s#$PWD/##" | cut -c1-230
grep -E "^(FAILED|ERROR)" red.txt | sed -E 's/ - .*//' | cut -c1-200
grep -A9 "slowest" red.txt
date -u
