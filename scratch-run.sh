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
echo "cores $(nproc)"; date -u
(timeout 420 python -u review/hand.py > hand.txt 2>&1; echo "hand exit $?" >> hand.txt) &
timeout 420 python -u review/random_people.py review/old_compared_run.py 240 3 > random.txt 2>&1; echo "random exit $?" >> random.txt
wait
echo "--- hand"; cut -c1-1300 hand.txt | tail -60
echo "--- random"; cut -c1-1900 random.txt | tail -40
date -u
echo "--- planted"
timeout 780 python -u review/planted.py . /tmp/planted 560 2>&1 | cut -c1-400 | tail -60
date -u
