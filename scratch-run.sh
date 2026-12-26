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
D=src/populace_dynamics/from_2024
T=tests/from_2024
for f in $(find src tests -name "*.py" -o -name "*.json" | sort); do [ -f old/$f ] && { cmp -s $f old/$f || echo "differs: $f"; }; done
sha256sum $D/*.py | cut -c1-16,65- 
black -q --check -l 79 $D/columns.py $T/*.py; echo "black $?"
ruff check --select E,W,F,I,B,UP --ignore E501 $D/columns.py $T | tail -5
for f in $T/test_*.py; do echo "$(basename $f) $(python -m pytest -q -p no:cacheprovider --tb=line $f 2>&1 | tail -1)"; done
python -c "import os, populace_dynamics as p; print(os.path.relpath(p.__file__))"
timeout 800 python mine/faults.py
