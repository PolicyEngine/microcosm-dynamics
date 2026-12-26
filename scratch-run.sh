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
export PYTHONPATH=$PWD/src:$PWD/mine
run() { python -m pytest -q -p no:cacheprovider -p standins --tb=no $1 | grep -E "^FAILED|^ERROR|passed" | cut -c1-150; }
echo "== own cases"
python mine/cases.py 2>&1 | tail -40
echo "== every test on the final code"
run $T
echo "== the reviewed tests on the final code"
cp old/$T tests/test_old_ones.py; run tests/test_old_ones.py; rm tests/test_old_ones.py
echo "== the new tests on the old module"
cp $S keep.py; cp old/$S $S; run $T | grep -E "span|gap|failed"; cp keep.py $S; rm keep.py
black -q --check -l 79 $S $T; echo "black $?"
ruff check --select E,W,F,I,B,UP --ignore E501 $S $T | tail -15
python mine/more.py | cut -c1-190
python mine/faults_first.py | tail -1
python mine/faults.py | tail -1
