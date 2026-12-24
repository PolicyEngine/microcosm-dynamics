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
export PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 COLUMNS=230
T=tests/group_breakdowns/test_compared_run.py
L=tests/estimates/test_lifetime_measures.py
P=src/populace_dynamics/group_breakdowns/compared_run.py
M=src/populace_dynamics/estimates/lifetime_measures.py
FIVE="tests/group_breakdowns/test_cola.py tests/group_breakdowns/test_common.py tests/group_breakdowns/test_fra68.py tests/group_breakdowns/test_uniform_cut.py tests/group_breakdowns/test_uniform_cut_properties.py"
echo "## format"
python -m black --check -q $P $M $T $L && echo black ok
python -m ruff check -q --config 'lint.isort.known-first-party=["populace_dynamics"]' $P $M $T $L && echo ruff ok
new=$PWD; old=$(mktemp -d)
cp -r src tests scripts data docs review pyproject.toml "$old"/
cp review/before/compared_run.py "$old/$P"; cp review/before/lifetime_measures.py "$old/$M"
for d in "$new" "$old"; do cp review/test_digests.py "$d/tests/group_breakdowns/test_digests.py"; done
py() { python -m pytest -q -p no:cacheprovider -p no:warnings "$@"; }
(cd "$new" && PYTHONPATH=$new/src timeout 700 python -m pytest -q -p no:cacheprovider --tb=short -rf --durations=12 $T > /tmp/new.txt 2>&1) &
(cd "$old" && PYTHONPATH=$old/src timeout 700 python -m pytest -q -p no:cacheprovider --tb=line -rf $T $L > /tmp/old.txt 2>&1) &
(cd "$new" && PYTHONPATH=$new/src timeout 700 python -m pytest -q -p no:cacheprovider --tb=short -rf $L tests/estimates/test_lifetime_measures_properties.py > /tmp/lm.txt 2>&1
 PYTHONPATH=$new/src:$new timeout 300 python review/same_measures.py > /tmp/same.txt 2>&1
 PYTHONPATH=$new/src timeout 500 python -m pytest -q -p no:cacheprovider --tb=no -rfE $FIVE > /tmp/five-new.txt 2>&1) &
(cd "$old" && PYTHONPATH=$old/src timeout 500 python -m pytest -q -p no:cacheprovider --tb=no -rfE $FIVE > /tmp/five-old.txt 2>&1
 DIGESTS=/tmp/d-old.txt PYTHONPATH=$old/src timeout 300 python -m pytest -q -s -p no:cacheprovider --tb=short tests/group_breakdowns/test_digests.py > /tmp/dig-old.txt 2>&1
 cd "$new"; DIGESTS=/tmp/d-new.txt PYTHONPATH=$new/src timeout 300 python -m pytest -q -s -p no:cacheprovider --tb=short tests/group_breakdowns/test_digests.py > /tmp/dig-new.txt 2>&1) &
wait
echo "## the program's tests, new files"; grep -v "Warning\|^  warn" /tmp/new.txt | tail -90 | cut -c1-230
echo "## the measures' tests, new files"; tail -12 /tmp/lm.txt | cut -c1-230
echo "## measures by default, old against new"; tail -5 /tmp/same.txt | cut -c1-230
echo "## five other files"; for x in new old; do echo "$x"; grep -E "^(FAILED|ERROR)" /tmp/five-$x.txt | sed 's/ - .*//' ; tail -1 /tmp/five-$x.txt; done
echo "## new tests, old program"; grep -E "^(FAILED|ERROR)|passed|failed" /tmp/old.txt | cut -c1-230
echo "## what moved"; diff /tmp/d-old.txt /tmp/d-new.txt | cut -c1-600; wc -l /tmp/d-old.txt /tmp/d-new.txt
echo "## same people"; grep -E "same|people counted|passed|failed|Error" /tmp/dig-new.txt | cut -c1-230; tail -3 /tmp/dig-old.txt | cut -c1-230
