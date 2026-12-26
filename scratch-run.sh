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
export PYTHONPATH=$PWD/src:$PWD:$PWD/mine
python -c 'import populace_dynamics.engine as e; print("imports", e.__name__)' 2>&1 | tail -12
S=src/populace_dynamics/engine
M="$S/di_entitlement.py $S/entrant_domains.py"
T="tests/test_di_entitlement_domains.py tests/test_entrant_domains.py tests/test_m6_engine_di_entitlement.py"
python -c 'import populace_dynamics.engine' 2>/dev/null || exit 1
black -q --diff -l 79 $M $T | head -120
black -q --check -l 79 $M $T && echo "black clean"
ruff check --select E,W,F,I,B,UP --ignore E501 $M $T | tail -20
for t in $T; do echo "== $t"; python -m pytest -q -p no:cacheprovider --tb=short $t 2>&1 | tail -45 | cut -c1-200; done
mkdir -p new; cp $M new/
for f in $M; do cp old/$f $f; done
echo "== new tests on the old code"
python -m pytest -q -p no:cacheprovider --tb=line tests/test_di_entitlement_domains.py 2>&1 | grep -E "^FAILED|passed|failed" | cut -c1-170 | sed 's/\[.*\]//' | sort | uniq -c
cp new/di_entitlement.py new/entrant_domains.py $S/
python mine/faults.py
