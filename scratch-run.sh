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
S="src/populace_dynamics/from_2024"; T="tests/from_2024"
export PYTHONPATH="$PYTHONPATH:$PWD/mine:$PWD/$T"
sha256sum $S/in_payment.py $T/test_in_payment.py
echo "--- the small tests on the module as it is"
python -m pytest mine/test_holes.py -q -p no:cacheprovider --tb=line -rfE; echo "pytest exit $?"
echo "--- more drawn homes, and whom the change touches"
timeout 500 python -W error mine/more.py; echo "more exit $?"
echo "--- the faults that got through"
python mine/plants.py; echo "plants exit $?"
echo "--- with the change"
python mine/fix.py; sha256sum $S/in_payment.py
python -m pytest $T/test_in_payment.py mine/test_holes.py -q -p no:cacheprovider --tb=line -rfE; echo "pytest exit $?"
black --line-length 79 --check $S/in_payment.py; echo "black exit $?"
exit 0
