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
#!/usr/bin/env bash
set -u
F="tests/group_breakdowns/test_compared_tables.py tests/group_breakdowns/test_source_groups.py"
python -c "import sys, numpy, pandas; print(sys.version, numpy.__version__, pandas.__version__)"
python -c "import numpy; print('longdouble bytes', numpy.dtype(numpy.longdouble).itemsize)"
python -c "import pyarrow; print('pyarrow', pyarrow.__version__)" 2>&1 | tail -1
sha256sum $F
echo "== black"; black --version; black --check --diff $F 2>&1 | head -150
echo "== ruff"; ruff --version; ruff check $F 2>&1 | tail -40
echo "== both files"; date -u +%T
COLUMNS=200 python -m pytest -q -rf --tb=short --durations=12 -p no:cacheprovider tests/group_breakdowns 2>&1 | tail -150
echo "== helpers"; date -u +%T
python mine/helpers.py 2>&1 | tail -120
echo "== numbers"; python mine/numbers_in_tests.py 2>&1 | tail -80
echo "== faults"; date -u +%T
python mine/faults.py 2>&1 | tail -400
echo "== inside the tests"; date -u +%T
python mine/inside.py 2>&1 | tail -60
echo "== seeds"; date -u +%T
python mine/seeds.py 2>&1 | tail -200
date -u +%T
