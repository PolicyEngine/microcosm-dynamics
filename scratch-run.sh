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
note() { echo "$1 exit $2"; [ "$2" = 0 ] || bad=1; }
echo "--- versions"; python --version; python -c "import numpy, pandas; print(numpy.__version__, pandas.__version__)"
echo "--- lint"
black --quiet --line-length 79 --check $S $T; note black $?
ruff check --no-cache --isolated --select E,W,F,I,B,UP --ignore E501 --line-length 79 --config 'lint.isort.known-first-party=["populace_dynamics"]' $S $T; note ruff $?
echo "--- hashes"; sha256sum $S/*.py $T/*.py
echo "--- tests"; python -m pytest $T -q -p no:cacheprovider --tb=short; note pytest $?
echo "--- first fail"; timeout 200 python mine/first_fail.py; note "first fail" $?
echo "--- example"; python mine/example.py; note example $?
echo "--- probe"; timeout 240 python mine/probe.py only every_cell last_ages alone rows_and_numbers in_the_gate the_object other_specs stationary; note probe $?
echo "--- faults"; timeout 660 python mine/faults.py; note faults $?
echo "--- a second test_deaths.py elsewhere"
mkdir -p tests/elsewhere; printf 'def test_other():\n    pass\n' > tests/elsewhere/test_deaths.py
python -m pytest tests -q -p no:cacheprovider --collect-only 2>&1 | grep -v "::" | tail -6
printf '"""Tests of the projection from 2024."""\n' > $T/__init__.py
python -m pytest tests -q -p no:cacheprovider 2>&1 | tail -2
rm $T/__init__.py
echo "--- hashes after"; sha256sum $S/*.py $T/*.py
exit $bad
