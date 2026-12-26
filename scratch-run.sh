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
F="src/populace_dynamics/group_breakdowns/compared_run.py scripts/run_compared_groups_registered.py tests/group_breakdowns/test_compared_run.py src/populace_dynamics/estimates/lifetime_measures.py tests/estimates/test_lifetime_measures.py"
sha256sum $F | cut -c1-140
python -m black -q --check -l 79 $F; echo "black $?"
python -m ruff check --no-cache --select E,W,F,I,B,UP --ignore E501 --config 'lint.isort.known-first-party=["populace_dynamics"]' $F | tail -5
# Six of the tests need files that this copy doesn't have. They run only where GITHUB_ACTIONS is set.
unset GITHUB_ACTIONS
P=src/populace_dynamics/group_breakdowns/compared_run.py
rm -rf /tmp/old; cp -r . /tmp/old; cp review/before_compared_run.py /tmp/old/$P
(python -m pytest -q -rs -p no:cacheprovider --tb=short tests/group_breakdowns/test_compared_run.py > /tmp/log1 2>&1; echo "exit $?" >> /tmp/log1) &
(python -m pytest -q -p no:cacheprovider --tb=short tests/estimates/test_lifetime_measures.py > /tmp/log2 2>&1; echo "exit $?" >> /tmp/log2) &
(PYTHONPATH=$PWD/src timeout 900 python review/mine.py /tmp/new.json where > /tmp/new.txt 2>&1; echo "exit $?" >> /tmp/new.txt) &
(cd /tmp/old && PYTHONPATH=/tmp/old/src timeout 900 python review/mine.py /tmp/old.json > /tmp/old.txt 2>&1; echo "exit $?" >> /tmp/old.txt) &
wait
for n in 1 2; do echo "--- log $n"; grep -E "^(E   [A-Za-z ]|E  +assert|ERROR|SKIPPED|FAILED)" /tmp/log$n | sort | uniq -c | cut -c1-210 | head -30; tail -2 /tmp/log$n | cut -c1-200; done
echo "--- my cases, program now"; tail -c 3000 /tmp/new.txt
echo "--- my cases, program before the repair"; grep -v "^NOT" /tmp/old.txt | cut -c1-400
echo "--- both, row by row"; python review/compare.py /tmp/old.json /tmp/new.json | cut -c1-1800
