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
export PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 PYTHONUNBUFFERED=1 PYTHONPATH=$PWD/src:$PWD/review COLUMNS=200
R=review; o=$(mktemp -d)
one() { timeout 800 python -m pytest -q -p no:cacheprovider -p fixed --tb=short tests/group_breakdowns/test_compared_run.py > $o/tests.txt 2>&1; echo "exit $?" >> $o/tests.txt; }
two() {
  timeout 60 python -c "import fix, runpy, sys; fix.use(True); sys.argv = ['attacks.py', 'lines']; runpy.run_path('review/attacks.py', run_name='__main__')" > $o/lines.txt 2>&1
  timeout 300 python $R/sizes.py 483 240 1 > $o/s1.txt 2>&1; timeout 300 python $R/sizes.py 6600 240 1 > $o/s2.txt 2>&1
  timeout 220 python $R/hostile.py 170 0 > $o/hostile.txt 2>&1
}
three() { timeout 700 python $R/reason.py 0 3 620 > $o/r1.txt 2>&1; }
four() { timeout 420 python $R/stricter.py 12000 0 10 > $o/strict.txt 2>&1; timeout 360 python $R/reason.py 1 3 300 > $o/r2.txt 2>&1; }
one & two & three & four & wait
echo "## the program's own tests with the repair"; grep -E "^FAILED|^ERROR|passed|failed|^exit|^E  " $o/tests.txt | cut -c1-190 | tail -24
echo "## shares 3a to 3d with the repair"; grep -E "^#|main" $o/lines.txt | cut -c1-420
for x in s1 s2 hostile r1 r2 strict; do echo "## $x"; cut -c1-560 $o/$x.txt | tail -26; done
