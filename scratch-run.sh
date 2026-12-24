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
P=src/populace_dynamics/group_breakdowns/compared_run.py
M=src/populace_dynamics/estimates/lifetime_measures.py
L="tests/estimates/test_lifetime_measures.py tests/estimates/test_lifetime_measures_properties.py"
FILES="$P $M scripts/run_compared_groups_registered.py $T tests/estimates/test_lifetime_measures.py"
nproc; echo "## the files"; sha256sum $FILES
python -m black --check -q $FILES && echo black ok
python -m ruff check -q --config 'lint.isort.known-first-party=["populace_dynamics"]' $FILES && echo ruff ok
new=$PWD; o=$(mktemp -d); old=$(mktemp -d)
cp -r src tests scripts data docs pyproject.toml "$old"/; cp review/before/compared_run.py "$old/$P"
python -m pytest --collect-only -q -p no:cacheprovider $T | grep "::" > $o/all
half=$(( $(wc -l < $o/all) / 2 )); head -n $half $o/all > $o/one; tail -n +$((half + 1)) $o/all > $o/two; wc -l < $o/all
whole() { timeout $1 python -m pytest -q -p no:cacheprovider --tb=short -rfs $3 > $o/$2 2>&1; echo "exit $?" >> $o/$2; }
NEW="age_in_the_wave or two_birth_years or two_pairs_of_fifths or any_sets_of_rows or several_cases or share_that_shows or without_a_fifth or alternative_differences"
(whole 560 r1 @$o/one; timeout 420 python review/mutate.py 0/2 > $o/m0 2>&1) &
(whole 560 r2 @$o/two; timeout 420 python review/mutate.py 1/2 > $o/m1 2>&1) &
(whole 200 r3 "$L"
 (cd "$old"; PYTHONPATH=$old/src timeout 200 python -m pytest -q -p no:cacheprovider --tb=line -rfE $T -k "$NEW" > $o/old 2>&1)
 PYTHONPATH=$new/src timeout 200 python review/attacks.py x > $o/attacks 2>&1
 PYTHONPATH=$new/src timeout 90 python review/sets.py 40 > $o/sets 2>&1
 PYTHONPATH=$new/src timeout 90 python review/edges.py > $o/edges 2>&1) &
(QUICK=1 SEED=101 PER_KIND=20 SHOW=2 PYTHONPATH=$new/src timeout 420 python review/compare.py > $o/people 2>&1
 PYTHONPATH=$new/src timeout 560 python review/plain.py cut:483:0,1,2,3,4,5,6,7,8,9 cut:3000:0,1,2,3,4,5,6,7,8,9 figure:3000:0,1,2,3,4,5,6,7,8,9 > $o/plain 2>&1) &
wait
for r in r1 r2 r3; do echo "## $r"; grep -E "^(FAILED|ERROR|SKIPPED) |passed|failed|^exit" $o/$r | cut -c1-170; done
echo "## new tests on the program before"; grep -E "^(FAILED|ERROR) |passed|failed" $o/old | cut -c1-190
echo "## attacks"; cut -c1-330 $o/attacks | tail -32
echo "## sets"; tail -2 $o/sets | cut -c1-300; echo "## by hand"; head -20 $o/edges | cut -c1-200
echo "## person by person"; grep "pool\|differ\|kinds:\|Error" $o/people | cut -c1-170
echo "## ordinary populations"; grep -E "^(cut|figure) [0-9]+ [0-9] \|" $o/plain | grep -v "before: {} | newly dropped \[\] | shares changed \[\] | no stop" | cut -c1-260; sed -n '/^## SUM/,$p' $o/plain | cut -c1-120; tail -1 $o/plain | cut -c1-200
echo "## lines out"; cat $o/m0 $o/m1 | cut -c1-190
