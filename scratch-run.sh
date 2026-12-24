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
set -u
NEW="src/populace_dynamics/mortality_ses/earnings_*.py"
python -m black --version; python -m ruff --version; python --version
python -m black --check $NEW tests/mortality_ses; echo "black: $?"
python -m ruff check $NEW tests/mortality_ses; echo "ruff: $?"
sha256sum $NEW tests/mortality_ses/*
python -m pytest tests/mortality_ses -q -p no:warnings -p no:cacheprovider \
  --tb=short --durations=5 2>&1 | tail -150
python mine/faults.py
