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
sha256sum $F
black --check $F 2>&1 | tail -2; ruff check $F 2>&1 | tail -3
date -u +%T
COLUMNS=200 python -m pytest -q -rf --tb=short -p no:cacheprovider tests/group_breakdowns 2>&1 | tail -20
date -u +%T
python mine/helpers.py 2>&1 | grep -v "^holds"
python mine/helpers.py 2>&1 | grep "at the worst\|at least"
date -u +%T
python mine/inside.py 2>&1 | tail -150
date -u +%T
