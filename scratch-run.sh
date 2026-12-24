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
export PYTHONPATH="$PYTHONPATH:$PWD/mine"
said() { echo "$1 exit $2"; [ "$2" = 0 ] || bad=1; }
echo "--- hashes"; sha256sum $S/in_payment.py $T/*.py mine/ran.py
echo "--- lint"
black --line-length 79 --check $S/in_payment.py $T/test_in_payment.py; said black $?
ruff check --no-cache --isolated --select E,W,F,I,B,UP --ignore E501 --line-length 79 --config 'lint.isort.known-first-party=["populace_dynamics"]' $S/in_payment.py $T/test_in_payment.py; said ruff $?
echo "--- only docstrings differ from the module of the last run"
python mine/same_code.py mine/ran.py $S/in_payment.py; said "same code" $?
echo "--- the tests, a warning is a failure"
python -W error -m pytest $T -q -p no:cacheprovider --tb=short -W error; said tests $?
echo "--- cases by hand and drawn homes"
timeout 400 python -W error mine/compare.py quick; said compare $?
echo "all as expected: $([ $bad = 0 ] && echo yes || echo no)"
exit $bad
