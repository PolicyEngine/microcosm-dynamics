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
(SEED=31 PER_KIND=20 SHOW=2 try people 1050 python $r/compare3.py) &
(try hand 200 python $r/hand3.py
 for f in missing size late wave; do FAULT=$f SEED=57 PER_KIND=6 QUICK=1 PARTS="cola cut" SHOW=0 try fault-$f 250 python $r/compare3.py; done
 SEED=57 PER_KIND=6 QUICK=1 PARTS="cola cut" SHOW=2 try fault-none 250 python $r/compare3.py) &
(TINY=1 SCALE=2 DRAWS=2 try tiny 250 python $r/whole3.py; TEST=cola SCALE=8 DRAWS=3 SEED=41 try cola 850 python $r/whole3.py) &
(TEST=fra68 SCALE=5 DRAWS=2 SEED=43 try fra68 1050 python $r/whole3.py) &
wait
echo "## by hand"; tail -20 $o/hand | cut -c1-260
echo "## person by person"; grep -v "^user\|^sys\|^$" $o/people | cut -c1-420 | head -90
for f in none missing size late wave; do echo "## fault: $f"; grep "differ\|Error\|exit\|real\|people [0-9]*, only" $o/fault-$f | cut -c1-170 | head -30; done
echo "## start to end, tiny"; tail -30 $o/tiny | cut -c1-420
echo "## start to end, test 1"; tail -70 $o/cola | cut -c1-900
echo "## start to end, test 3"; tail -70 $o/fra68 | cut -c1-900
