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
T="tests/from_2024"; S="src/populace_dynamics/from_2024"
echo "--- versions"; python --version; python -c "import numpy, pandas; print(numpy.__version__, pandas.__version__)"
echo "--- lint"
black --line-length 79 --check $S $T; echo "black exit $?"
ruff check --no-cache --isolated --select E,W,F,I,B,UP --ignore E501 --line-length 79 --config 'lint.isort.known-first-party=["populace_dynamics"]' $S $T; echo "ruff exit $?"
echo "--- hashes"; sha256sum $S/*.py $T/*.py
echo "--- probe"; timeout 420 python mine/probe.py; echo "probe exit $?"
echo "--- example"; python mine/example.py; echo "example exit $?"
echo "--- faults"; timeout 600 python mine/faults.py; echo "faults exit $?"
echo "--- the fault list of the report"; timeout 480 python mine/their_faults.py; echo "exit $?"
echo "--- hashes after"; sha256sum $S/*.py
exit 0
