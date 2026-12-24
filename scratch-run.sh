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
# The finished files: the whole test file, Black and Ruff, then each new piece of text out in turn.
P=src/populace_dynamics/group_breakdowns/compared_run.py
S=scripts/run_compared_groups_registered.py
T=tests/group_breakdowns/test_compared_run.py
sha256sum $P $S $T
python -c "import pandas, numpy, sys; print('python', sys.version.split()[0], 'pandas', pandas.__version__, 'numpy', numpy.__version__)"
python -m pytest $T -q -p no:cacheprovider --tb=short -rfEs > all.txt 2>&1
echo "pytest exit code $?"
grep -n "passed\|failed" all.txt | tail -1
echo "--- failures"
sed -n '/= FAILURES =/,$p' all.txt | head -c 15000
echo "--- Black"
python -m black --version
python -m black --check --diff $P $S $T 2>&1 | head -120
echo "--- Ruff"
python -m ruff --version
python -m ruff check --config pyproject.toml --config 'lint.isort.known-first-party=["populace_dynamics"]' $P $S $T
echo "Ruff exit code $?"
echo "--- each new piece of text out"
python review/text_lines.py
echo "text_lines.py exit code $?"
sha256sum $P $S $T
exit 0
