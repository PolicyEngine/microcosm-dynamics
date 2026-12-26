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
S=src/populace_dynamics/engine
M="$S/di_entitlement.py $S/entrant_domains.py"
T="tests/test_di_entitlement_domains.py tests/test_entrant_domains.py tests/test_m6_engine_di_entitlement.py"
black -q --diff -l 79 $M $T | head -60
black -q --check -l 79 $M $T && echo "black clean"
ruff check --select E,W,F,I,B,UP --ignore E501 $M $T | tail -20
for t in $T; do echo "== $t"; python -m pytest -q -p no:cacheprovider --tb=short $t 2>&1 | tail -15 | cut -c1-200; done
python mine/compare.py > new.txt 2> new.err; tail -3 new.err | cut -c1-200
mkdir keep; cp $M keep/
for m in $M; do cp old/$m $m; done
echo "== the old code"
python -m pytest -q -p no:cacheprovider --tb=no tests/test_di_entitlement_domains.py 2>&1 | grep -o '::test_[a-z_0-9]*' | sort | uniq -c
python mine/compare.py > old.txt 2> old.err; tail -3 old.err | cut -c1-200
cp keep/*.py $S/
echo "== compared"; cat new.txt | grep PIN; diff old.txt new.txt && echo "old and new agree on $(wc -l < new.txt) lines"
python mine/faults.py
