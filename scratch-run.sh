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
T=tests/group_breakdowns/test_compared_run.py
python -m ruff check --no-cache --output-format concise --select E,W,F,I,B,UP --ignore E501 --config 'lint.isort.known-first-party=["populace_dynamics"]' src/populace_dynamics/group_breakdowns/compared_run.py scripts/run_compared_groups_registered.py $T | tail -15
python -m pytest -q -p no:cacheprovider --tb=short --durations=12 $T > /tmp/log 2>&1
echo "exit $?"
grep -E "^(E   [A-Za-z ]|E  +assert|FAILED|ERROR|tests/.*: in |src/.*: in )" /tmp/log | cut -c1-230 | head -150
tail -30 /tmp/log | cut -c1-200
