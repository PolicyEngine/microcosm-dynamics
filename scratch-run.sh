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
python -m black -q --check -l 79 $F; echo "black $?"; python -m black -q --diff -l 79 $F | head -40
python -m ruff check --no-cache --select E,W,F,I,B,UP --ignore E501 --config 'lint.isort.known-first-party=["populace_dynamics"]' $F | tail -3
nproc
# Six of the tests need files that this copy doesn't have. They run only where GITHUB_ACTIONS is set.
unset GITHUB_ACTIONS
(python -m pytest -q -p no:cacheprovider --tb=short --durations=8 tests/group_breakdowns/test_compared_run.py > /tmp/log1 2>&1; echo "exit $?" >> /tmp/log1) &
(python -m pytest -q -p no:cacheprovider --tb=short tests/estimates/test_lifetime_measures.py tests/estimates/test_lifetime_measures_properties.py > /tmp/log2 2>&1; echo "exit $?" >> /tmp/log2) &
cp review/test_old_and_new.py tests/group_breakdowns/
(PYTHONPATH=tests/group_breakdowns python -m pytest -q -s -p no:cacheprovider --tb=short tests/group_breakdowns/test_old_and_new.py > /tmp/log3 2>&1; echo "exit $?" >> /tmp/log3) &
cp review/test_random.py tests/group_breakdowns/
(PYTHONPATH=tests/group_breakdowns python -m pytest -q -s -p no:cacheprovider --tb=short tests/group_breakdowns/test_random.py > /tmp/log4 2>&1; echo "exit $?" >> /tmp/log4) &
wait
for n in 1 2 3 4; do echo "--- log $n"; grep -E "^(E   [A-Za-z ]|E  +assert|FAILED|ERROR|AGREE|SAME|.*SAME |.*AGREE |tests/.*: in |src/.*: in )" /tmp/log$n | cut -c1-230 | head -60; tail -2 /tmp/log$n | cut -c1-200; done
grep -E "^[0-9.]+s (call|setup)" /tmp/log1 | cut -c1-120
rm tests/group_breakdowns/test_old_and_new.py tests/group_breakdowns/test_random.py
echo "--- planted mistakes"
python review/mutants.py | cut -c1-330
