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
say() { echo "$1: exit $2, $SECONDS s"; [ "$2" = "${3:-0}" ] || { echo "NOT AS WANTED: $1"; bad=1; }; }
cp -r mine/data/external/fr_2026_21796 data/external/
python -c "import sys, numpy, pandas, pytest; print(sys.version.split()[0], numpy.__version__, pandas.__version__, pytest.__version__)"
echo "--- hashes"; sha256sum $S/*.py $T/*.py data/external/fr_2026_21796/*
echo "--- lint"
black --line-length 79 --check $S $T; say black $?
ruff check --no-cache --isolated --select E,W,F,I,B,UP --ignore E501 --line-length 79 --config 'lint.isort.known-first-party=["populace_dynamics"]' $S $T; say ruff $?
awk 'length > 79 {print FILENAME":"FNR": "$0}' $S/*.py $T/*.py
echo "--- the tests"; timeout 400 python -W error::FutureWarning -m pytest $T -q -p no:cacheprovider --tb=short -rs; say tests $?
echo "--- the new tests on the three modules of the run before"
mkdir -p old && cp -r src tests old/ && ln -s $PWD/data old/data && cp mine/before/*.py old/$S/
(cd old && PYTHONPATH=$PWD/src timeout 300 python -m pytest $T/test_from_2024_{runner,in_payment,widowing,worked_example}.py -q -p no:cacheprovider --tb=no -rfE | grep "^FAILED\|^ERROR\|passed" | cut -c1-170); echo "$SECONDS s"
echo "--- the worked example, by cell"; timeout 60 python mine/cells.py > cells.txt; r=$?; grep -A200 "no cell differs\|: .*, not " cells.txt; say cells $r
echo "--- the money"; timeout 300 python mine/money/all.py 3000 3000 2>&1 | cut -c1-900; say money ${PIPESTATUS[0]}
echo "--- the run by a second program"
for part in ten chances edges stops printed homes file; do
  timeout 200 python mine/run/main.py $part > part.txt 2>&1; r=$?
  case $part in stops) grep -c "^  ok" part.txt; grep -v "^  ok" part.txt;; printed) grep "^the list\|^===" part.txt;; *) cut -c1-420 part.txt;; esac
  say "$part" $r
done
timeout 200 python mine/run/more.py | cut -c1-260; say more ${PIPESTATUS[0]}
echo "--- 100,000 households"; timeout 300 python mine/big.py 100000 1 > big.txt; r=$?; sed '/^What the run leaves out/,/^The lines with/d' big.txt; say big $r
echo "--- 20,000 households with more events"; timeout 200 python mine/big.py 20000 2 mixed > mixed.txt; r=$?; sed '/^What the run leaves out/,/^The lines with/d' mixed.txt | grep -v " 0          0.00"; say mixed $r
echo "--- faults"
timeout $((1185 - SECONDS)) python mine/faults.py $((1130 - SECONDS)) last widowing payments seams runner patch announced tables | grep -v "^ok"; say faults ${PIPESTATUS[0]}
exit $bad
