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
T=tests/group_breakdowns/test_compared_run.py
FILES="src/populace_dynamics/group_breakdowns/compared_run.py src/populace_dynamics/estimates/lifetime_measures.py scripts/run_compared_groups_registered.py $T tests/estimates/test_lifetime_measures.py"
echo "## the files"; sha256sum $FILES
python -m black --check -q $FILES && echo black ok
python -m ruff check -q --config 'lint.isort.known-first-party=["populace_dynamics"]' $FILES && echo ruff ok
new=$PWD; o=$(mktemp -d)
python -m pytest --collect-only -q -p no:cacheprovider $T | grep "::" > $o/all
half=$(( $(wc -l < $o/all) / 2 )); head -n $half $o/all > $o/one; tail -n +$((half + 1)) $o/all > $o/two; wc -l < $o/all
whole() { timeout $1 python -m pytest -q -p no:cacheprovider --tb=short -rfs $3 > $o/$2 2>&1; echo "exit $?" >> $o/$2; }
(whole 900 r1 @$o/one) &
(whole 900 r2 @$o/two) &
(whole 300 r3 "tests/estimates/test_lifetime_measures.py tests/estimates/test_lifetime_measures_properties.py"
 timeout 300 python review/mutate.py "a small fifth never alone,less all left out,left out without a case,twice too often,beside another option" > $o/lines 2>&1
 PYTHONPATH=$new/src timeout 300 python review/time_shares.py > $o/time 2>&1) &
(SEED=404 PER_KIND=16 SHOW=2 PYTHONPATH=$new/src timeout 800 python review/compare.py > $o/people 2>&1) &
wait
for r in r1 r2 r3; do echo "## $r"; grep -E "^(FAILED|ERROR|SKIPPED) |passed|failed|^exit" $o/$r | cut -c1-170; done
echo "## lines out"; cut -c1-190 $o/lines
echo "## time"; tail -5 $o/time | cut -c1-200
echo "## person by person"; grep "pool\|differ\|Error" $o/people | cut -c1-170
