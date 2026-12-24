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
#!/bin/bash
set -u
python - <<'P'
import sys, numpy, pandas
print(sys.version.split()[0], numpy.__version__, pandas.__version__)
print("longdouble bytes", numpy.dtype(numpy.longdouble).itemsize)
try:
    import pyarrow
    print("pyarrow", pyarrow.__version__)
except ImportError:
    print("no pyarrow")
P
ls; sha256sum tests/group_breakdowns/test_*.py src/populace_dynamics/group_breakdowns/*.py
black --check -l 79 tests/group_breakdowns/test_compared_tables.py tests/group_breakdowns/test_source_groups.py
ruff check --isolated --line-length 79 --select E,W,F,I,B,UP --ignore E501 --config 'src=["src"]' tests/group_breakdowns
time python -m pytest -q -p no:cacheprovider --durations=5 tests/group_breakdowns 2>&1 | tail -20
PYTHONPATH=src:. python mine/helpers.py
python mine/drive.py
