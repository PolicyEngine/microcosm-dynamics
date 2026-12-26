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
export PYTHONPATH=$PYTHONPATH:$PWD/mine
T=tests/baselines/test_projected_bases.py
I=tests/baselines/test_baseline_invariants.py
B=src/populace_dynamics/baselines
P="python -m pytest -q -p standin -p no:cacheprovider --tb=no"
$P $T | tail -1
$P -rA $I | grep -E "^(PASSED|FAILED)" | sort > new.txt
cp $B/base.py keep.py; cp old/$B/base.py $B/base.py
$P -rA $I | grep -E "^(PASSED|FAILED)" | sort > was.txt
cp keep.py $B/base.py
wc -l new.txt was.txt; cmp new.txt was.txt && echo "same names and reasons on both"
sed 's/.*:://' new.txt | cut -c1-150
