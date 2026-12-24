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
T="tests/from_2024"; S="src/populace_dynamics/from_2024"; bad=0
say() { echo "$1: exit $2"; [ "$2" = "${3:-0}" ] || { echo "NOT AS WANTED: $1"; bad=1; }; }
cp -r mine/data/external/fr_2026_21796 data/external/
python -c "import sys, numpy, pandas, pytest; print(sys.version.split()[0], numpy.__version__, pandas.__version__, pytest.__version__)"
echo "--- hashes"; sha256sum $S/*.py $T/*.py data/external/fr_2026_21796/* | cut -c1-16,65-
echo "--- lint"
black --line-length 79 --check $S $T; say black $?
ruff check --no-cache --isolated --select E,W,F,I,B,UP --ignore E501 --line-length 79 --config 'lint.isort.known-first-party=["populace_dynamics"]' $S $T; say ruff $?
awk 'length > 79 {print FILENAME":"FNR": "$0}' $S/*.py $T/*.py
echo "--- the tests"; timeout 400 python -W error::FutureWarning -m pytest $T -q -p no:cacheprovider --tb=short -rs --durations=6; say tests $?
echo "--- a second folder with the names of the other tests"
mkdir -p tests/elsewhere; printf 'def test_other():\n    pass\n' | tee tests/elsewhere/test_deaths.py > tests/elsewhere/test_columns.py
python -m pytest tests -q -p no:cacheprovider --collect-only 2>&1 | grep -v "::" | tail -3
echo "--- the same tests on the pieces as they came"
mkdir -p old && cp -r src tests old/ && ln -s $PWD/data old/data && cp mine/before/*.py old/$S/
(cd old && PYTHONPATH=$PWD/src timeout 300 python -m pytest $T -q -p no:cacheprovider --tb=no -rfE | cut -c1-150); say "old code, failures wanted" $? 0
echo "--- the worked example, by cell"; timeout 60 python mine/cells.py > cells.txt; r=$?; grep -A200 "no cell differs\|: .*, not " cells.txt; say cells $r
echo "--- 100,000 households"; timeout 400 python mine/big.py 100000 1 > big.txt; r=$?; cat big.txt; say big $r
echo "--- faults"
timeout 250 python mine/faults.py 220 announced patch seams; say "faults, announced and seams" $?
timeout 500 python mine/faults.py 420 tables runner; say "faults, tables and runner" $?
exit $bad
