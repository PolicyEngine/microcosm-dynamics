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
export PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 COLUMNS=200
T=tests/group_breakdowns/test_compared_run.py
L="tests/estimates/test_lifetime_measures.py tests/estimates/test_lifetime_measures_properties.py"
FILES="src/populace_dynamics/group_breakdowns/compared_run.py src/populace_dynamics/estimates/lifetime_measures.py scripts/run_compared_groups_registered.py $T tests/estimates/test_lifetime_measures.py"
echo "## the files"; sha256sum $FILES
python -m black --check -q $FILES && echo black ok
python -m ruff check -q --config 'lint.isort.known-first-party=["populace_dynamics"]' $FILES && echo ruff ok
python -m pytest --collect-only -q -p no:cacheprovider $T | grep "::" > /tmp/all.txt
half=$(( $(wc -l < /tmp/all.txt) / 2 ))
head -n $half /tmp/all.txt > /tmp/one.txt; tail -n +$((half + 1)) /tmp/all.txt > /tmp/two.txt
wc -l /tmp/all.txt /tmp/one.txt /tmp/two.txt
(timeout 1080 python -m pytest -q -p no:cacheprovider --tb=short -rfs @/tmp/one.txt > /tmp/r1.txt 2>&1; echo "exit $?" >> /tmp/r1.txt) &
(timeout 1080 python -m pytest -q -p no:cacheprovider --tb=short -rfs @/tmp/two.txt > /tmp/r2.txt 2>&1; echo "exit $?" >> /tmp/r2.txt) &
(timeout 1080 python -m pytest -q -p no:cacheprovider --tb=short -rfs $L > /tmp/r3.txt 2>&1; echo "exit $?" >> /tmp/r3.txt) &
wait
for r in r1 r2 r3; do echo "## $r"; grep -E "^(FAILED|ERROR|SKIPPED) |passed|failed|^exit|^[.FsE]+ +\[" /tmp/$r.txt | cut -c1-200; done
