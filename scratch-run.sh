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
say() { echo "exit $1"; [ "$1" = 0 ] || bad=1; }
echo "--- lint"
black --line-length 79 --check $S/{columns,start_invented,runner,families}.py $T; say $?
ruff check --no-cache --isolated --select E,W,F,I,B,UP --ignore E501 --line-length 79 --config 'lint.isort.known-first-party=["populace_dynamics"]' $S/{columns,start_invented,runner,families}.py $T; say $?
awk 'length > 79 {print FILENAME":"FNR": "$0}' $S/{columns,start_invented,runner,families}.py $T/*.py
echo "--- hashes"; sha256sum $S/*.py $T/*.py mine/in_payment.py mine/widowing.py | cut -c1-12,65-
echo "--- the tests"; timeout 300 python -m pytest $T -q -p no:cacheprovider --tb=short -rs; say $?
echo "--- the same tests on the code as it was: two have to fail"
mkdir -p old && cp -r src tests old/ && ln -s $PWD/data old/data && cp mine/before/*.py old/$S/
(cd old && PYTHONPATH=$PWD/src timeout 300 python -m pytest $T -q -p no:cacheprovider --tb=no -rfE); echo "exit $?, 1 is wanted"
mkdir all && cp -r src tests all/ && ln -s $PWD/data all/data && cp mine/in_payment.py mine/widowing.py all/$S/ && cp -r mine all/
cd all; export PYTHONPATH=$PWD/src
echo "--- all tests, with payments and widowing in place"; timeout 300 python -W error::FutureWarning -m pytest $T -q -p no:cacheprovider --tb=short -rs; say $?
echo "--- a recovery at home and a child's amount"; timeout 60 python mine/recovery.py; say $?
echo "--- ten cases"; timeout 60 python mine/run_ten.py; say $?
echo "--- drawn households"; timeout 200 python mine/drawn.py 1500; say $?
echo "--- in other orders"; timeout 120 python mine/orders.py 300; say $?
echo "--- the invented file"; timeout 100 python mine/invented.py 1500; say $?
echo "--- 100,000 households"; timeout 300 python -W ignore mine/big.py 100000 all > big.txt; r=$?; grep -v "^- \|^  [a-z(]" big.txt | head -30; say $r
cd ..; export PYTHONPATH=$PWD/src
echo "--- faults, without payments and widowing"; timeout 700 python mine/faults.py > faults.txt; r=$?
grep -c "^ok" faults.txt; grep -v "^ok" faults.txt; tail -40 faults.txt | cut -d"|" -f1-3; say $r
exit $bad
