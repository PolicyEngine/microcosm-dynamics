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
date -u
timeout 210 python -u review/hand.py recount stops_of_the_finished_test > hand.txt 2>&1; echo "hand exit $?" >> hand.txt
echo "--- hand"; cut -c1-1300 hand.txt | tail -40
date -u
echo "--- planted"
FIRST=11 timeout 860 python -u review/planted.py . /tmp/planted 780 2>&1 | cut -c1-400 | tail -60
date -u
