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
HERE=src/populace_dynamics/mortality_ses
NEW="$HERE/earnings_groups.py $HERE/earnings_model.py $HERE/earnings_ratios.py"
python -m black --version
python -m black --check $NEW tests/mortality_ses; echo "black: $?"
python -m black --diff -q $NEW tests/mortality_ses | head -40
python -m ruff check $NEW tests/mortality_ses; echo "ruff: $?"
sha256sum $NEW tests/mortality_ses/*
echo "the new tests on the programs as they were:"
mkdir keep; cp $HERE/earnings_ratios.py $HERE/earnings_groups.py keep/
cp mine/old/earnings_ratios.py mine/old/earnings_groups.py $HERE/
python -m pytest tests/mortality_ses -q -p no:warnings -p no:cacheprovider \
  --tb=no -rfE 2>&1 | grep -aE "^FAILED|^ERROR|passed|failed" \
  | cut -c1-170
cp keep/earnings_ratios.py keep/earnings_groups.py $HERE/
echo "the new tests on the new programs:"
python -m pytest tests/mortality_ses -q -p no:warnings -p no:cacheprovider \
  --tb=short 2>&1 | tail -60
date -u; timeout 420 python mine/second.py 2000 400; echo "second: $?"
date -u; python mine/faults.py; date -u
sha256sum $NEW
