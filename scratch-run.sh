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
# Each new line out in turn, then a probe of two kinds of spouses.
sha256sum src/populace_dynamics/group_breakdowns/compared_run.py tests/group_breakdowns/test_compared_run.py
python review/lines.py
echo "lines.py exit code $?"
echo "--- probe"
python review/probe.py 2>&1 | tail -40
exit 0
