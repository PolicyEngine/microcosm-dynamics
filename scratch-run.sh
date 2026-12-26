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
sha256sum $P review/before_compared_run.py $T | cut -c1-140
unset GITHUB_ACTIONS
rm -rf /tmp/both; cp -r . /tmp/both
# The same people before and after.
(cd /tmp/both && cp review/test_before_and_after.py tests/group_breakdowns/ && PYTHONPATH=/tmp/both/src:tests/group_breakdowns python -m pytest -q -s -p no:cacheprovider --tb=short tests/group_breakdowns/test_before_and_after.py > /tmp/log4 2>&1; echo "exit $?" >> /tmp/log4) &
echo "--- planted mistakes"
timeout 900 python review/planted.py 16 17 18 19 20 21 22 23 24
wait
echo "--- before and after"
grep -E "^(E   [A-Za-z ]|E  +assert|FAILED|ERROR|.*SAME )" /tmp/log4 | cut -c1-210; tail -2 /tmp/log4 | cut -c1-200
