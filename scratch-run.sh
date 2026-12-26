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
P=src/populace_dynamics/group_breakdowns/compared_run.py
T=tests/group_breakdowns/test_compared_run.py
sha256sum $P $T review/before_compared_run.py | cut -c1-140
# Six of the tests need files that this copy doesn't have. They run only where GITHUB_ACTIONS is set.
unset GITHUB_ACTIONS
python -m black -q --check -l 79 $P $T; echo "black $?"
python -m ruff check --no-cache --select E,W,F,I,B,UP --ignore E501 --config 'lint.isort.known-first-party=["populace_dynamics"]' $P $T | tail -5
rm -rf /tmp/old; cp -r . /tmp/old; cp review/before_compared_run.py /tmp/old/$P
(PYTHONPATH=$PWD/src timeout 900 python review/mine.py /tmp/new.json where > /tmp/new.txt 2>&1; echo "exit $?" >> /tmp/new.txt) &
(cd /tmp/old && PYTHONPATH=/tmp/old/src timeout 900 python review/mine.py /tmp/old.json > /tmp/old.txt 2>&1; echo "exit $?" >> /tmp/old.txt) &
timeout 1020 python review/slips.py 3 > /tmp/slips.txt 2>&1 &
wait
echo "--- my cases, program now"; tail -c 6000 /tmp/new.txt
echo "--- my cases, program before the repair"; cut -c1-260 /tmp/old.txt | tail -n 60
echo "--- both, row by row"; python review/compare.py /tmp/old.json /tmp/new.json | cut -c1-2500
echo "--- slips"; cat /tmp/slips.txt
