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
export PYTHONPATH=$PYTHONPATH:$PWD/mine:$PWD
T=tests/baselines/test_projected_bases.py
I=tests/baselines/test_baseline_invariants.py
B=src/populace_dynamics/baselines
OWN="$B/base.py $B/cbo2026_long_term.py $B/tr2026_intermediate.py $T $I"
black -q --check -l 79 $OWN; echo black $?
black -q --diff -l 79 $OWN | head -40
touch tests/test_benefit_parameter_path.py
ruff check --select E,W,F,I,B,UP --ignore E501 $OWN | tail -15; rm tests/test_benefit_parameter_path.py
P="python -m pytest -q -p standin -p no:cacheprovider"
echo "--- final code"; $P --tb=short $T | tail -30
$P --tb=no -rA $I | grep -E "^(PASSED|FAILED|ERROR)" | sort > new.txt
echo "--- probe"; python mine/probe.py 2>&1 | tail -40
echo "--- old code, new tests"; cp $B/base.py keep.py; cp old/$B/base.py $B/base.py
$P --tb=no -rfE $T | grep -E "^(FAILED|ERROR)|passed|failed" | sed 's/.*:://' | cut -c1-150
$P --tb=no -rA $I | grep -E "^(PASSED|FAILED|ERROR)" | sort > was.txt
cp keep.py $B/base.py
cut -d' ' -f1 new.txt | sort | uniq -c; cmp new.txt was.txt && echo "invariants: same names and reasons on both"
echo "--- faults"; python mine/faults.py
