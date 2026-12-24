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
export PYTHONDONTWRITEBYTECODE=1 OPENBLAS_NUM_THREADS=1 COLUMNS=200
P=src/populace_dynamics/group_breakdowns/compared_run.py
M=src/populace_dynamics/estimates/lifetime_measures.py
nproc
new=$PWD; old=$(mktemp -d); fix=$(mktemp -d); t=$(mktemp -d)
for d in "$old" "$fix"; do cp -r src tests scripts data docs pyproject.toml "$d"/; done
cp review/before/compared_run.py "$old/$P"; cp review/before/lifetime_measures.py "$old/$M"
python review/fix.py "$fix"
try() { # tree, output, variables...
  local tree=$1 out=$2; shift 2
  (cd "$tree" && time env PYTHONPATH=$tree/src "$@" timeout 700 python "$new/review/compare.py") > "$out" 2>&1
}
(try "$new" $t/n1 SEED=101 PER_KIND=20 SHOW=2 DUMP=$t/new.pkl; try "$new" $t/n4 QUICK=1 SEED=404 PER_KIND=16 SHOW=0) &
(try "$old" $t/o1 SEED=101 PER_KIND=20 SHOW=0 DUMP=$t/old.pkl; try "$fix" $t/f1 QUICK=1 SEED=101 PER_KIND=20 SHOW=2) &
(try "$new" $t/n2 QUICK=1 SEED=202 PER_KIND=16 SHOW=0; try "$new" $t/n3 QUICK=1 SEED=303 PER_KIND=16 SHOW=0
 cd "$fix"; PYTHONPATH=$fix/src python "$new/review/edges.py" > $t/e-fix 2>&1) &
(cd "$fix" && PYTHONPATH=$fix/src timeout 700 python -m pytest -q -p no:cacheprovider --tb=line -rfE tests/group_breakdowns/test_compared_run.py > $t/tests-fix 2>&1) &
wait
echo "## the repaired program, first population"; grep -v "^user\|^sys\|cases found" $t/n1 | cut -c1-200
for n in 2 3 4; do echo "## the repaired program, population $n"; grep "pool\|differ\|kinds:\|Error\|real" $t/n$n | grep -v "differ 0" | cut -c1-190; grep -c "differ 0" $t/n$n; done
echo "## the unchanged program, first population"; grep "differ\|kinds\|Error\|real" $t/o1 | cut -c1-330
echo "## the tried fix, first population"; grep "pool\|differ\|kinds:\|Error\|real" $t/f1 | cut -c1-200
echo "## what moved"; python review/moved.py $t/old.pkl $t/new.pkl 2>&1 | cut -c1-260
echo "## by hand, tried fix"; head -8 $t/e-fix | cut -c1-200
echo "## the program's tests on the tried fix"; grep -E "^(FAILED|ERROR)|passed|failed" $t/tests-fix | cut -c1-150
