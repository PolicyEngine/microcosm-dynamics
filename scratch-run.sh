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
export PYTHONPATH=$PWD/src:$PWD/mine PYTHONWARNINGS=ignore
sha256sum mine/third.py src/populace_dynamics/mortality_ses/earnings_*.py | cut -c 1-90
part() { name=$1; shift; ( timeout 960 python "$@"; echo "code $?" ) > $o/$name.txt 2>&1; }
o=$PWD/../out; mkdir -p $o ../old
cp -r . ../copy; cp -r . ../copy2
cp mine/*.py ../old/; cp mine/old/prints.py ../old/prints.py
( part lists mine/named_cases.py lists; part names mine/wrong_by_hand.py; part crowd ../old/crowds.py 1126 1127 60 1 ) &
( cd ../copy; export PYTHONPATH=$PWD/src:$PWD/mine; part additions mine/additions.py ) &
( cd ../copy2; export PYTHONPATH=$PWD/src:$PWD/mine; mkdir -p kept
  for f in ratios groups model; do cp src/populace_dynamics/mortality_ses/earnings_$f.py kept/; done
  for n in 0 1 2 3 4 5 6 7 8 9 10 11 12; do
    python mine/additions.py $n; echo "fault $n"
    timeout 200 python -m pytest tests/mortality_ses/test_earnings_ratios.py tests/mortality_ses/test_earnings_groups.py tests/mortality_ses/test_earnings_model.py -q -p no:warnings -p no:cacheprovider -o tmp_path_retention_policy=none --tb=no 2>&1 | grep -E "^FAILED|passed|failed" | cut -c 1-170 | tail -6
  done ) > $o/tests.txt 2>&1 &
part prints mine/compare_prints.py 300000 303000 600 1 &
wait
for f in lists names crowd additions tests; do echo "##### $f"; tail -c 5000 $o/$f.txt; done
echo "##### prints"; head -c 900 $o/prints.txt; echo ...; sed -n '/^kinds/,$p' $o/prints.txt | cut -c 1-150
