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
S="src/populace_dynamics/from_2024"; T="tests/from_2024"; bad=0
say() { echo "exit $1"; [ "$1" = 0 ] || bad=1; }
sha256sum $S/*.py mine/in_payment.py mine/widowing.py | cut -c1-12,65-
cp mine/in_payment.py mine/widowing.py $S/
echo "--- as it stands: the invented file"; timeout 100 python mine/invented.py 2000; say $?
echo "--- as it stands: two orders"; timeout 60 python mine/mixed.py; say $?
echo "--- as it stands: 100,000 households"; timeout 400 python -W ignore mine/big.py 100000 all | grep -v "^- \|^  [a-z(]" | head -30; say ${PIPESTATUS[0]}
echo "--- with the proposed changes"; python mine/fix.py; say $?
black --line-length 79 --check $S/runner.py $S/start_invented.py $T; say $?
ruff check --no-cache --isolated --select E,W,F,I,B,UP --ignore E501 --line-length 79 --config 'lint.isort.known-first-party=["populace_dynamics"]' $S/runner.py $S/start_invented.py $T; say $?
awk 'length > 79 {print FILENAME":"FNR": "$0}' $S/*.py $T/*.py
timeout 300 python -m pytest $T -q -p no:cacheprovider --tb=short -rs; say $?
export SEED=424242
echo "--- other households"; timeout 200 python mine/drawn.py 1500; say $?
timeout 200 python mine/orders.py 400; say $?
timeout 60 python mine/run_ten.py; say $?
timeout 200 python mine/fuzz.py 6000; say $?
echo "--- my faults, with the proposed changes"; timeout 420 python mine/faults.py; say $?
exit $bad
