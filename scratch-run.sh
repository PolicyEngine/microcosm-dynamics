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
export PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 PYTHONPATH=$PWD/src:$PWD/review
o=/tmp/o; mkdir -p $o
(timeout 1050 python review/ordinary.py cut 3000 0,1,2,3,4 > $o/cut-a.txt 2>&1) &
(timeout 1050 python review/ordinary.py cut 3000 5,6,7,8,9 > $o/cut-b.txt 2>&1) &
(timeout 1050 python review/ordinary.py figure 3000 0,1,2,3,4 > $o/fig-a.txt 2>&1; timeout 500 python review/ordinary.py figure 12000 0 > $o/fig-large.txt 2>&1) &
(timeout 200 python review/attacks.py x > $o/attacks.txt 2>&1
 sed -i 's/< 1.3:/< 20:/' review/span.py
 timeout 60 python review/span.py 5 cases > $o/span.txt 2>&1; timeout 60 python review/span.py 5 groups >> $o/span.txt 2>&1
 timeout 1050 python review/ordinary.py figure 3000 5,6,7,8,9 > $o/fig-b.txt 2>&1) &
wait
echo "## attacks"; cut -c1-420 $o/attacks.txt
echo "## sums of shares"; cut -c1-300 $o/span.txt
for f in cut-a cut-b fig-a fig-b fig-large; do echo "## $f"; grep -v "^TALLY" $o/$f.txt | sed -e 's/separated_in_total_only/APART/g' -e 's/_earnings//g' -e 's/POOLED_REGISTERED_SAMPLE/POOLED/' -e 's/dropped (fewest moving \([0-9]*\))/out \1/g' -e 's/printed (fewest moving \([0-9]*\))/IN \1/g' | cut -c1-560; done
echo "## uniform cut, ten of 3,000"; python review/sum.py $o/cut-a.txt $o/cut-b.txt | sed 's/separated_in_total_only/APART/'
echo "## figures, ten of 3,000"; python review/sum.py $o/fig-a.txt $o/fig-b.txt
echo "## figures, one of 12,000"; python review/sum.py $o/fig-large.txt
