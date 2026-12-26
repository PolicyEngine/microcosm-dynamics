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
python -m black -q --check -l 79 $F; echo "black $?"; python -m black -q --diff -l 79 $F | head -60
python -m ruff check --no-cache --select E,W,F,I,B,UP --ignore E501 --config 'lint.isort.known-first-party=["populace_dynamics"]' $F | tail -12
nproc
# Six of the tests need files that this copy doesn't have. They run only where GITHUB_ACTIONS is set.
unset GITHUB_ACTIONS
P=src/populace_dynamics/group_breakdowns/compared_run.py
T=tests/group_breakdowns/test_compared_run.py
rm -rf /tmp/new /tmp/both; cp -r . /tmp/new; cp -r . /tmp/both
(python -m pytest -q -rs -p no:cacheprovider --durations=8 --tb=short $T > /tmp/log1 2>&1; echo "exit $?" >> /tmp/log1) &
(python -m pytest -q -p no:cacheprovider --tb=short tests/estimates/test_lifetime_measures.py > /tmp/log2 2>&1; echo "exit $?" >> /tmp/log2) &
# The new tests with the program as it was.
(cd /tmp/new && cp review/before_compared_run.py $P && PYTHONPATH=/tmp/new/src python -m pytest -q -p no:cacheprovider --tb=line $T -k "rule_ or table_6 or public_check or minimum or private" > /tmp/log3 2>&1; echo "exit $?" >> /tmp/log3) &
# The same people before and after.
(cd /tmp/both && cp review/test_before_and_after.py tests/group_breakdowns/ && PYTHONPATH=/tmp/both/src:tests/group_breakdowns python -m pytest -q -s -p no:cacheprovider --tb=short tests/group_breakdowns/test_before_and_after.py > /tmp/log4 2>&1; echo "exit $?" >> /tmp/log4) &
wait
for n in 1 2 3 4; do echo "--- log $n"; grep -E "^(E   [A-Za-z ]|E  +assert|FAILED|ERROR|SKIPPED|SAME|.*SAME |tests/.*: in |src/.*: in |[0-9.]+s call)" /tmp/log$n | sort | uniq -c | cut -c1-210 | head -70; tail -2 /tmp/log$n | cut -c1-200; done
rm -rf /tmp/new /tmp/both
echo "--- planted mistakes"
timeout 660 python review/planted.py
