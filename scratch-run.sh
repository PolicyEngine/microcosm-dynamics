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
R=review; o=$(mktemp -d); nproc; sha256sum src/populace_dynamics/group_breakdowns/compared_run.py | cut -c1-20
ord() { timeout $1 python $R/ordinary.py $2 $3 $4 $5 $6 $o/$7.tally $8 > $o/$7.txt 2>&1; echo "exit $? $7" >> $o/$7.txt; }
one() {
  timeout 200 python $R/attacks.py > $o/attacks.txt 2>&1; echo "exit $?" >> $o/attacks.txt
  ord 200 cut 483 0 20 1 cut483 2
  timeout 330 python $R/hostile.py 270 0 > $o/hostile.txt 2>&1; echo "exit $?" >> $o/hostile.txt
  timeout 300 python -m pytest -q -p no:cacheprovider -p fixed --tb=line tests/group_breakdowns/test_compared_run.py > $o/tests.txt 2>&1
}
two() { ord 420 cut 3000 0 10 1 cut3a 3; ord 650 cut 12000 0 5 1 cut12a 2; }
three() { ord 420 both 3000 0 10 2 both3 2; ord 650 both 12000 0 10 2 both12 2; }
four() { ord 600 cut 12000 5 10 1 cut12b 1; ord 480 both 11405 100 101 20 real 2; }
one & two & three & four & wait
echo "## attacks"; cut -c1-520 $o/attacks.txt
echo "## hostile"; cut -c1-330 $o/hostile.txt | tail -34
echo "## the program's own tests with the repair"; grep -E "^FAILED|^ERROR|passed|failed" $o/tests.txt | cut -c1-150
python $R/add.py $o/*.tally | cut -c1-1900
for x in cut483 cut3a cut12a cut12b both3 both12 real; do echo "## $x"; cut -c1-600 $o/$x.txt | tail -9; done
