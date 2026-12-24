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
P=src/populace_dynamics/group_breakdowns/compared_run.py
M=src/populace_dynamics/estimates/lifetime_measures.py
nproc
new=$PWD; old=$(mktemp -d); t=$(mktemp -d)
cp -r src tests scripts data docs pyproject.toml "$old"/
cp review/before/compared_run.py "$old/$P"; cp review/before/lifetime_measures.py "$old/$M"
cp review/test_same.py "$new/tests/group_breakdowns/"; cp review/test_same.py "$old/tests/group_breakdowns/"
try() { # tree, output, variables...
  local tree=$1 out=$2; shift 2
  (cd "$tree" && time env PYTHONPATH=$tree/src "$@" timeout 1000 python "$new/review/compare.py") > "$out" 2>&1
}
same() {
  (cd "$1" && DIGESTS=$2 PYTHONPATH=$1/src timeout 900 python -m pytest -q -p no:cacheprovider --tb=short -rfE tests/group_breakdowns/test_same.py) > "$2.txt" 2>&1
}
(try "$new" $t/n1 SEED=101 PER_KIND=20 SHOW=3 DUMP=$t/new.pkl; try "$new" $t/n4 SEED=404 PER_KIND=15 SHOW=1) &
(try "$old" $t/o1 SEED=101 PER_KIND=20 SHOW=0 DUMP=$t/old.pkl; same "$old" $t/d-old) &
(try "$new" $t/n2 SEED=202 PER_KIND=15 SHOW=1; same "$new" $t/d-new) &
(try "$new" $t/n3 SEED=303 PER_KIND=15 SHOW=1
 cd "$new"; PYTHONPATH=$new/src python review/edges.py > $t/e-new 2>&1
 cd "$old"; PYTHONPATH=$old/src python "$new/review/edges.py" > $t/e-old 2>&1) &
wait
echo "## the repaired program, first population"; grep -v "^user\|^sys" $t/n1 | cut -c1-260
for n in 2 3 4; do echo "## the repaired program, population $n"; grep "differ\|kinds:\|Error\|real" $t/n$n | grep -v "differ 0" | cut -c1-230; grep -c "differ 0" $t/n$n; done
echo "## the unchanged program, first population"; grep "differ\|Error\|real" $t/o1 | cut -c1-230
echo "## what moved"; python review/moved.py $t/old.pkl $t/new.pkl 2>&1 | cut -c1-260
echo "## by hand, repaired"; cut -c1-230 $t/e-new
echo "## by hand, unchanged"; grep -v "by the plan" $t/e-old | cut -c1-230
echo "## fixtures, digests that differ"; tail -3 $t/d-old.txt; tail -3 $t/d-new.txt; wc -l < $t/d-old; wc -l < $t/d-new
diff $t/d-old $t/d-new | grep "^[<>]" | sed 's/ [0-9a-f]*$//' | cut -c3- | sort -u | cut -c1-150
echo "the same:"; comm -12 <(sort $t/d-old) <(sort $t/d-new) | sed 's/ [0-9a-f]*$//' | awk -F' \\| ' '{print $1" | "$2" | "$3" | "$4}' | sort | uniq -c | cut -c1-120
