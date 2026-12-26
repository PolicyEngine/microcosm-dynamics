python - <<'EOF_KEEP' || exit 99
import json, os, shutil, subprocess
told = json.load(open("mine/told.json"))
for sha, paths in told["old"].items():
    subprocess.run(["git", "fetch", "-q", "--depth", "1", "origin", sha], check=True)
    for path in paths:
        found = subprocess.run(["git", "show", f"FETCH_HEAD:{path}"], capture_output=True)
        if found.returncode == 0:
            os.makedirs(os.path.dirname("old/" + path), exist_ok=True); open("old/" + path, "wb").write(found.stdout)
keep = set(told["keep"])
every = [p for p in subprocess.run(["git", "ls-files", "-z"], capture_output=True, text=True, check=True).stdout.split("\0") if p]
gone = [p for p in every if p not in keep and not p.startswith("mine/")]
for p in gone: os.remove(p)
shutil.rmtree(".git")
print(len(every) - len(gone), "files kept,", len(gone), "removed")
EOF_KEEP
export PYTHONPATH=$PWD/src PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
echo "=== the script's output ==="
S=src/populace_dynamics/award_share_score.py
T=tests/test_award_share_score.py
Q="python -m pytest -q -p no:cacheprovider -p standins --tb=line "
export PYTHONPATH=$PWD/src:$PWD/mine
cp $S keep.py
echo "== own cases"
python mine/probe.py 2>&1 | cut -c1-300 | tail -90
echo "== the new tests on the old module"
cp old/$S $S
$Q --tb=no $T | grep -E "^FAILED|passed|failed|rror" | cut -c1-170 | tail -40
cp keep.py $S
echo "== all tests on the new module"
$Q $T | tail -9 | cut -c1-600
echo "== the reviewed tests on the new module"
cp old/$T tests/test_old_ones.py
$Q --tb=no tests/test_old_ones.py | grep -E "^FAILED|passed" | cut -c1-200
rm tests/test_old_ones.py
echo "== format"
black -q --check -l 79 $S $T; echo "black $?"
black -q --diff -l 79 $S $T | head -40
ruff check --select E,W,F,I,B,UP --ignore E501 $S $T | tail -15
echo "== planted faults"
python mine/faults.py
