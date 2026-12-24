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
export PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 PYTHONUNBUFFERED=1 COLUMNS=230
sha256sum src/populace_dynamics/group_breakdowns/compared_run.py src/populace_dynamics/estimates/lifetime_measures.py scripts/run_compared_groups_registered.py
export PYTHONPATH=$PWD/src
o=$(mktemp -d); r=review
try() { local out=$1; shift; (time timeout "$@") > $o/$out 2>&1; echo "exit $?" >> $o/$out; }
(TINY=1 SCALE=2 DRAWS=2 try tiny 200 python $r/whole3.py
 TINY=1 SCALE=4 DRAWS=2 SEED=46 try tiny2 200 python $r/whole3.py
 try hand 300 python $r/hand3.py
 SEED=83 PER_KIND=14 QUICK=1 PARTS="cola cut" SHOW=2 try people 450 python $r/compare3.py) &
(TEST=cola SCALE=14 DRAWS=2 SEED=44 VARIANTS="no pay outside the cohort" try cola 1060 python $r/whole3.py) &
(TEST=fra68 SCALE=10 DRAWS=2 SEED=45 VARIANTS="the losses as unknown years" try fra68 1060 python $r/whole3.py) &
wait
echo "## by hand"; tail -22 $o/hand | cut -c1-260
echo "## person by person"; grep -v "^user\|^sys\|^$" $o/people | cut -c1-420 | head -40
echo "## start to end, 30 people"; tail -45 $o/tiny | cut -c1-600
echo "## start to end, 60 people"; tail -45 $o/tiny2 | cut -c1-600
echo "## start to end, test 1"; tail -45 $o/cola | cut -c1-900
echo "## start to end, test 3"; tail -45 $o/fra68 | cut -c1-900
