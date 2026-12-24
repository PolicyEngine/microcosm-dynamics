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
python -m black --check $NEW tests/mortality_ses; echo "black: $?"
python -m ruff check $NEW tests/mortality_ses; echo "ruff: $?"
sha256sum $NEW tests/mortality_ses/*
python -m pytest tests/mortality_ses -q -p no:warnings -p no:cacheprovider \
  --tb=short 2>&1 | tail -80
date -u; python mine/second.py 3000 600; date -u
echo "the same with a slip planted; both kinds have to differ:"
cp $HERE/earnings_ratios.py $HERE/earnings_groups.py mine/
sed -i 's/MAX_AGE if is_last else item.lower\[band + 1\] - 1/MAX_AGE if is_last else upper/' $HERE/earnings_ratios.py
sed -i 's/_INDEXING_AGE = 60/_INDEXING_AGE = 61/' $HERE/earnings_groups.py
python mine/second.py 200 60 | grep -v "^  "
cp mine/earnings_ratios.py mine/earnings_groups.py $HERE/
sha256sum $HERE/earnings_ratios.py $HERE/earnings_groups.py
python mine/faults.py; date -u
