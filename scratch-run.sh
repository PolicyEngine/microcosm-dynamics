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
export PYTHONPATH=$PWD/src:$PWD
S=src/populace_dynamics
M="$S/beneficiary_type.py $S/priced_household.py $S/benefit_totals.py"
T="tests/test_beneficiary_type.py tests/test_priced_household.py tests/test_benefit_totals.py"
black -q --check -l 79 $M $T && echo "black clean"
ruff check --select E,W,F,I,B,UP --ignore E501 $M $T | tail -20
python mine/stubs.py
for t in $T; do echo "== $t"; python -m pytest -q -p no:cacheprovider --tb=short $t 2>&1 | tail -30 | cut -c1-170; done
echo "== own cases"
python -m pytest -q -p no:cacheprovider --tb=short mine/test_cases.py 2>&1 | tail -60 | cut -c1-170
echo "== old code, new tests"
mkdir keep; cp $M keep/
for m in $M; do cp old/$m $m; done
python -m pytest -q -p no:cacheprovider --tb=no $T 2>&1 | tail -40 | cut -c1-150
cp keep/* $S/
python mine/faults.py
