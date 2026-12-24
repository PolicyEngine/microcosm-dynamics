python - <<'EOF_KEEP' || exit 99
import os, shutil, subprocess
keep = set(open("review/keep.txt").read().split("\n"))
every = [p for p in subprocess.run(["git", "ls-files", "-z"], capture_output=True, text=True, check=True).stdout.split("\0") if p]
gone = [p for p in every if p not in keep and not p.startswith("review/")]
for p in gone: os.remove(p)
shutil.rmtree(".git")
print(len(every) - len(gone), "files kept,", len(gone), "removed")
EOF_KEEP
echo "=== the script's output ==="
export PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 PYTHONUNBUFFERED=1 PYTHONPATH=$PWD/src:$PWD/review
R=review; o=/tmp/o; mkdir -p $o
one() {
  timeout 680 python $R/ordinary.py cut 3000 0,1,2,3,4 $o/cut-a 2>&1
  timeout 300 python -m pytest -q -p no:cacheprovider -p repaired --tb=line -rf tests/group_breakdowns/test_compared_run.py > $o/tests.txt 2>&1
  echo "## the program's own tests with the three repairs laid over it"; grep -E "^FAILED|^ERROR|passed|failed" $o/tests.txt | cut -c1-170
}
two() {
  timeout 680 python $R/ordinary.py cut 3000 5,6,7,8,9 $o/cut-b 2>&1
  (timeout 90 python $R/pins.py x 60 3000; timeout 90 python $R/slow.py x 20) 2>&1 | cut -c1-300
}
three() {
  timeout 500 python $R/ordinary.py figure 3000 0,1,2,3,4 $o/fig-a 2>&1
  timeout 420 python $R/ordinary.py figure 12000 0 $o/fig-large 2>&1
}
four() {
  timeout 150 python $R/attacks.py x > $o/attacks.txt 2>&1; echo "## attacks on the program as it stands"; cut -c1-420 $o/attacks.txt | tail -40
  timeout 100 python $R/attacks.py x left sets cases > $o/again.txt 2>&1; echo "## the same with the three repairs"; cut -c1-330 $o/again.txt | tail -24
  (timeout 40 python $R/span.py 5 cases; timeout 40 python $R/span.py 5 groups; timeout 90 python $R/pins.py x 60 1000) > $o/pins.txt 2>&1; echo "## sums of shares"; cut -c1-300 $o/pins.txt | tail -20
  timeout 500 python $R/ordinary.py figure 3000 5,6,7,8,9 $o/fig-b 2>&1
}
one & two & three & four & wait
echo "## SUM uniform cut, ten of 3,000"; python $R/sum.py $o/cut-a $o/cut-b | cut -c1-620
echo "## SUM figures, ten of 3,000"; python $R/sum.py $o/fig-a $o/fig-b | cut -c1-420
echo "## SUM figures, one of 12,000"; python $R/sum.py $o/fig-large | cut -c1-300
