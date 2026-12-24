python - <<'EOF_KEEP' || exit 99
import os, shutil, subprocess
keep = set(open("sent/keep.txt").read().split("\n"))
every = [p for p in subprocess.run(["git", "ls-files", "-z"], capture_output=True, text=True, check=True).stdout.split("\0") if p]
gone = [p for p in every if p not in keep and not p.startswith("sent/")]
for p in gone: os.remove(p)
shutil.rmtree(".git")
shutil.copytree("sent/over", ".", dirs_exist_ok=True)
if os.path.isdir("sent/mine"): shutil.move("sent/mine", "mine")
shutil.rmtree("sent")
print(len(every) - len(gone), "files kept,", len(gone), "removed")
EOF_KEEP
export PYTHONPATH=$PWD/src PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
echo "=== the script's output ==="
S="src/populace_dynamics/from_2024"; T="tests/from_2024"; bad=0
say() { echo "$1: exit $2, $SECONDS s"; [ "$2" = "$3" ] || { echo "NOT AS WANTED: $1"; bad=1; }; }
cp -r mine/data/external/fr_2026_21796 data/external/
sha256sum $S/*.py | cut -c1-12,65-
echo "--- second round"; timeout 500 python mine/more.py; say "second round" $? 0
echo "--- the proposed changes"
mkdir -p fixed half && cp -r src tests fixed/ && ln -s $PWD/data fixed/data
cp -r src tests half/ && ln -s $PWD/data half/data
python mine/fix.py fixed; cp fixed/$T/test_from_2024_runner.py half/$T/
black --line-length 79 --check fixed/$S fixed/$T; say black $? 0
ruff check --no-cache --isolated --select E,W,F,I,B,UP --ignore E501 --line-length 79 --config 'lint.isort.known-first-party=["populace_dynamics"]' fixed/$S fixed/$T; say ruff $? 0
echo "new tests, old runner"
(cd half && PYTHONPATH=$PWD/src timeout 300 python -m pytest $T/test_from_2024_runner.py -q -p no:cacheprovider --tb=line -rfE | tail -8 | cut -c1-200)
echo "new tests, new runner"
(cd fixed && PYTHONPATH=$PWD/src timeout 300 python -W error::FutureWarning -m pytest $T -q -p no:cacheprovider --tb=short -rs | tail -12 | cut -c1-200; exit ${PIPESTATUS[0]}); say "all tests" $? 0
exit $bad
