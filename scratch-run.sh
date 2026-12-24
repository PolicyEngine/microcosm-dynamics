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
export PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 PYTHONUNBUFFERED=1 COLUMNS=230
T=tests/group_breakdowns/test_compared_run.py; R=review
FILES="src/populace_dynamics/group_breakdowns/compared_run.py src/populace_dynamics/estimates/lifetime_measures.py scripts/run_compared_groups_registered.py $T tests/estimates/test_lifetime_measures.py"
echo "## the files"; sha256sum $FILES
python -m black --check -q $FILES && echo black ok
python -m ruff check -q --config 'lint.isort.known-first-party=["populace_dynamics"]' $FILES && echo ruff ok
here=$PWD; o=$(mktemp -d)
python -m pytest --collect-only -q -p no:cacheprovider $T | grep "::" > $o/all
half=$(( $(wc -l < $o/all) / 2 )); head -n $half $o/all > $o/one; tail -n +$((half + 1)) $o/all > $o/two; wc -l < $o/all
whole() { timeout $1 python -m pytest -q -p no:cacheprovider --tb=short -rfs $3 > $o/$2 2>&1; echo "exit $?" >> $o/$2; }
my() { PYTHONPATH=$here/src:$here/$R timeout $1 python $R/$2.py "${@:4}" >> $o/$3 2>&1 || echo "exit $? $2 ${*:4}" >> $o/$3; }
ord() { my $1 ordinary $6 $2 $3 $4 $5 $7 $o/$6-$4.tally 1; }
one() {
  whole 840 r1 @$o/one
  for n in 483 1000; do my 90 scan scan $n 11 60 two; OLD=yes my 90 scan scan $n 11 45 two; OLD=yes my 90 scan scan $n 11 45 one; done
}
two() {
  whole 840 r2 @$o/two
  my 260 leaks leaks 200 0 two; OLD=yes my 260 leaks leaks 100 0 two
}
three() {
  whole 300 r3 "tests/estimates/test_lifetime_measures.py tests/estimates/test_lifetime_measures_properties.py"
  timeout 500 python $R/mutate.py > $o/faults 2>&1
  for k in ordinary thin; do for n in 483 3000 6600; do my 60 cost cost $n 7 14 $k; OLD=yes my 60 cost cost $n 7 6 $k; done; done
}
four() {
  OLD=yes my 60 lines lines; my 60 lines lines
  ord 200 cut 483 0 20 cut483 1; ord 200 cut 3000 0 10 cut3000 1; ord 120 both 3000 0 10 both3000 2
  ord 200 both 12000 0 4 both12000 2; ord 200 both 11405 100 101 both11405 20; ord 200 cut 12000 0 3 cut12000 1
}
one & two & three & four & wait
for r in r1 r2 r3; do echo "## $r"; grep -E "^(FAILED|ERROR|SKIPPED) |passed|failed|^exit" $o/$r | cut -c1-190; done
echo "## faults"; cut -c1-200 $o/faults
echo "## sets 3a to 3d"; grep -E "^##|^#|main|^exit|Error" $o/lines | cut -c1-520
echo "## scan"; cut -c1-260 $o/scan | tail -60
echo "## leaks"; grep -v "^HOSTILE" $o/leaks | cut -c1-260 | tail -40
echo "## cost"; cut -c1-420 $o/cost
for x in cut483 cut3000 both3000 both12000 both11405 cut12000; do echo "## $x"; tail -3 $o/$x | cut -c1-420; cat $o/$x-*.tally 2>/dev/null | grep -v "^0" | tr '\n\t' '; ' | cut -c1-1500; echo; done
