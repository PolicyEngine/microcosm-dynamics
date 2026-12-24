python - <<'EOF_KEEP' || exit 99
import os, shutil, subprocess
keep = set(open("review/keep.txt").read().split("\n"))
every = [p for p in subprocess.run(["git", "ls-files", "-z"], capture_output=True, text=True, check=True).stdout.split("\0") if p]
gone = [p for p in every if p not in keep and not p.startswith("review/")]
for p in gone: os.remove(p)
shutil.rmtree(".git")
print(len(every) - len(gone), "files kept,", len(gone), "removed")
EOF_KEEP
echo "=== the script's output ==="
export PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1
T=tests/group_breakdowns/test_compared_run.py
P=src/populace_dynamics/group_breakdowns/compared_run.py
M=src/populace_dynamics/estimates/lifetime_measures.py
new=$PWD; old=$(mktemp -d)
cp -r src tests scripts data docs pyproject.toml "$old"/
cp review/before/compared_run.py "$old/$P"; cp review/before/lifetime_measures.py "$old/$M"
(COLUMNS=260 timeout 1000 python review/mutate.py > /tmp/mutate.txt 2>&1) &
echo "## five other files, plain, one at a time"
for f in cola common fra68 uniform_cut uniform_cut_properties; do
  python -m pytest -q -p no:cacheprovider --tb=no -rfE tests/group_breakdowns/test_$f.py 2>&1 | grep -E "^(FAILED|ERROR)|passed|failed|error" | sed 's/ - .*//' | cut -c1-200
done
echo "## the program's tests"
COLUMNS=230 timeout 600 python -m pytest -q -p no:cacheprovider --tb=short -rf $T > /tmp/new.txt 2>&1
grep -E "^(FAILED|ERROR)|passed|failed" /tmp/new.txt | cut -c1-230
echo "## other callers, old against new"
(cd "$old" && PYTHONPATH=$old/src:$old python "$new/review/callers.py" > /tmp/c-old.txt 2>&1)
PYTHONPATH=$new/src:$new python review/callers.py > /tmp/c-new.txt 2>&1
diff /tmp/c-old.txt /tmp/c-new.txt && echo "the same"; cut -c1-160 /tmp/c-new.txt | tail -14
echo "## ordinary populations"
PYTHONPATH=$new/src:$new timeout 420 python review/ordinary.py 2>&1 | tail -20 | cut -c1-420
wait
echo "## each new line out"; cat /tmp/mutate.txt | cut -c1-230
