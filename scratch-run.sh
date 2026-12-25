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
set -u
export OMP_NUM_THREADS=1 PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=$PWD/src:$PWD/review
start=$(date +%s); date -u
timeout 60 python -u review/families.py 2>&1 | tail -8 | cut -c1-600
timeout 860 python -u review/survivors.py 2>&1 | tail -40 | cut -c1-500
date -u
left=$(( 1010 - ($(date +%s) - start) )); echo "seconds left $left"
if [ $left -gt 60 ]; then
  timeout $((left + 60)) python -u review/random_people.py review/old_compared_run.py $((left - 40)) 1 100 2>&1 | cut -c1-1900 | tail -40
fi
date -u
