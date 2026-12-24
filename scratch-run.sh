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
export PYTHONPATH="$PYTHONPATH:$PWD/mine"
python -c "import sys, numpy, pandas; print(sys.version.split()[0], numpy.__version__, pandas.__version__)"
echo "--- hashes"; sha256sum $S/in_payment.py $T/*.py mine/*_rules.py
echo "--- lint"
black --line-length 79 --check $S/in_payment.py $T/test_in_payment.py; echo "black exit $?"
ruff check --no-cache --isolated --select E,W,F,I,B,UP --ignore E501 --line-length 79 --config 'lint.isort.known-first-party=["populace_dynamics"]' $S/in_payment.py $T/test_in_payment.py; echo "ruff exit $?"
echo "--- tests, a warning is a failure"
python -W error -m pytest $T/test_in_payment.py -q -p no:cacheprovider --tb=short -W error; echo "pytest exit $?"
echo "--- comparison, a warning is a failure"
timeout 400 python -W error mine/compare.py; echo "compare exit $?"
echo "--- more faults"
timeout 600 python mine/plants.py; echo "plants exit $?"
exit 0
