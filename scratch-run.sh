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
T="tests/test_claim_months.py tests/test_claim_response.py tests/test_claim_table_tests.py tests/test_monthly_claiming.py"
S="src/populace_dynamics/claim_months.py src/populace_dynamics/claim_response.py src/populace_dynamics/claim_table_tests.py src/populace_dynamics/monthly_claiming.py"
black -q --check -l 79 $T $S && echo black ok
ruff check --select E,W,F,I,B,UP --ignore E501 $T $S | tail -5
echo "== now"
for t in $T; do python -m pytest -q --tb=short $t | tail -5; done
echo "== own cases"
python -m pytest -q --tb=short -p no:cacheprovider mine/cases.py | tail -40
echo "== new tests on the old code"
mkdir keep; cp $S keep/
for s in $S; do cp old/$s $s; done
for t in $T; do python -m pytest -q --tb=no -rfE $t | grep -E "^(FAILED|ERROR)|passed|failed" | sed 's/ - .*//;s/^.*:://;s/\[.*//' | sort | uniq -c; done
echo "== own cases on the old code"
python -m pytest -q --tb=no -rfE -p no:cacheprovider mine/cases.py | tail -12 | cut -c1-110
cp keep/* src/populace_dynamics/
echo "== faults"
time python mine/faults.py
