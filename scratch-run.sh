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
# The program as first handed in, with the new text tests. They have to fail where the text is missing or false.
P=src/populace_dynamics/group_breakdowns/compared_run.py
T=tests/group_breakdowns/test_compared_run.py
sha256sum $P $T
python -m pytest $T -v -p no:cacheprovider --tb=line -rfE -k "filled_in_year_can_raise or survey_leaves_open or marital_status_lasts or on_record" 2>&1 | cut -c1-420 | tail -60
python -m black --check --diff $T 2>&1 | head -60
python -m ruff check --config pyproject.toml --config 'lint.isort.known-first-party=["populace_dynamics"]' $T
exit 0
