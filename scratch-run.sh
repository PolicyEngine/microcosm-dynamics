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
D=tests/group_breakdowns; T=$D/test_compared_run.py
FILES="src/populace_dynamics/group_breakdowns/compared_run.py src/populace_dynamics/estimates/lifetime_measures.py scripts/run_compared_groups_registered.py $T tests/estimates/test_lifetime_measures.py"
echo "## the files"; sha256sum $FILES
python -m black --check -q $FILES && echo black ok || python -m black --diff -q $FILES
python -m ruff check -q --config 'lint.isort.known-first-party=["populace_dynamics"]' $FILES && echo ruff ok
new=$PWD; o=$(mktemp -d); export PYTHONPATH=$new/src
python -m pytest --collect-only -q -p no:cacheprovider $T | grep "::" > $o/all
half=$(( $(wc -l < $o/all) / 2 )); head -n $half $o/all > $o/one; tail -n +$((half + 1)) $o/all > $o/two; wc -l < $o/all
# Test 3 reads the same people under its own row and settings.
sed -e '/^def read_opening/,/^def survey/{s/exercise="cola"/exercise="fra68"/;s/"R0"/"F0"/g;s/TrackAConfig/FRA68Config/}' $T > $D/test_as_test3.py
diff $T $D/test_as_test3.py
cat $T review/whole.txt > $D/test_whole.py
whole() { timeout $1 python -m pytest -q -p no:cacheprovider --tb=short -rfs $3 > $o/$2 2>&1; echo "exit $?" >> $o/$2; }
(whole 900 r1 @$o/one) &
(whole 900 r2 @$o/two) &
(whole 300 r3 "tests/estimates/test_lifetime_measures.py tests/estimates/test_lifetime_measures_properties.py"
 timeout 200 python review/replay.py > $o/replay 2>&1
 whole 300 r4 "$D/test_as_test3.py -k loss"
 timeout 300 python -m pytest -q -s -p no:cacheprovider --tb=short $D/test_whole.py -k whole_file > $o/whole 2>&1) &
(timeout 1000 python review/lines.py > $o/lines 2>&1) &
wait
for r in r1 r2 r3 r4; do echo "## $r"; grep -E "^(FAILED|ERROR|SKIPPED) |passed|failed|^exit" $o/$r | cut -c1-170; done
echo "## why, if a new test failed"; grep -A22 -E "^_+ .*(loss|infinite)" $o/r1 $o/r2 $o/r4 | cut -c1-160 | head -120
echo "## lines out"; cut -c1-190 $o/lines
echo "## replay of test 2"; tail -8 $o/replay | cut -c1-200
echo "## whole file with losses"; tail -12 $o/whole | cut -c1-200
