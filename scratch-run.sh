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
echo "## format"
python -m black --check -q $P $M $T $L && echo black ok
python -m ruff check -q --config 'lint.isort.known-first-party=["populace_dynamics"]' $P $M $T $L && echo ruff ok
new=$PWD; old=$(mktemp -d)
cp -r src tests scripts data docs pyproject.toml "$old"/
cp review/before/compared_run.py "$old/$P"; cp review/before/lifetime_measures.py "$old/$M"
cp review/test_digests.py "$old/tests/group_breakdowns/"; cp review/test_digests.py tests/group_breakdowns/
five() {
  for f in cola common fra68 uniform_cut uniform_cut_properties; do
    python -m pytest -q -p no:cacheprovider --tb=no -rfE tests/group_breakdowns/test_$f.py 2>&1 | grep -E "^(FAILED|ERROR) |^[0-9]+ .*(passed|failed|error)" | sed -e 's/ - .*//' -e 's/ in [0-9.]*s.*//'
  done
}
(PYTHONPATH=$new/src timeout 900 python -m pytest -q -p no:cacheprovider --tb=short -rf $T $L tests/estimates/test_lifetime_measures_properties.py > /tmp/new.txt 2>&1) &
(cd "$old" && PYTHONPATH=$old/src timeout 900 python -m pytest -q -p no:cacheprovider --tb=line -rf $T $L > /tmp/old.txt 2>&1) &
(PYTHONPATH=$new/src:$new timeout 1000 python review/ordinary.py > /tmp/ordinary.txt 2>&1) &
(PYTHONPATH=$new/src five > /tmp/five-new.txt
 cd "$old"; PYTHONPATH=$old/src five > /tmp/five-old.txt
 DIGESTS=/tmp/d-old.txt PYTHONPATH=$old/src timeout 300 python -m pytest -q -p no:cacheprovider --tb=short tests/group_breakdowns/test_digests.py > /tmp/dig-old.txt 2>&1
 cd "$new"; DIGESTS=/tmp/d-new.txt PYTHONPATH=$new/src timeout 300 python -m pytest -q -p no:cacheprovider --tb=short tests/group_breakdowns/test_digests.py > /tmp/dig-new.txt 2>&1
 timeout 400 python review/mutate.py "a share within another,hides no row,go on from there,everybody left out,people behind each share" > /tmp/mutate.txt 2>&1) &
wait
echo "## whole files, new"; grep -E "^(FAILED|ERROR) |passed|failed" /tmp/new.txt | cut -c1-150
echo "## the same tests, old program"; grep -E "^(FAILED|ERROR) |passed|failed" /tmp/old.txt | cut -c1-200
echo "## five other files, old against new"; diff /tmp/five-old.txt /tmp/five-new.txt && echo "the same"; cat /tmp/five-new.txt
echo "## what moved"; diff /tmp/d-old.txt /tmp/d-new.txt | cut -c1-600; wc -l < /tmp/d-new.txt; grep -E " (people|benefits|ranked|careers) " /tmp/d-new.txt; tail -1 /tmp/dig-old.txt; tail -1 /tmp/dig-new.txt
echo "## ordinary populations"; tail -14 /tmp/ordinary.txt | cut -c1-420
echo "## changed lines out"; cut -c1-200 /tmp/mutate.txt
