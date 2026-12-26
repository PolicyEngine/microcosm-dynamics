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
set -u
P=src/populace_dynamics/open_population
T=tests/open_population
FILES="$P/immigrant_families.py $P/immigration_gate_cells.py $T/test_immigrant_families.py $T/test_immigration_gate_cells.py"
echo "== final code"
for f in immigration_gate_cells immigrant_families entry_ages; do
  python -m pytest -q -p no:cacheprovider --tb=short --durations=5 $T/test_$f.py 2>&1 | tail -45 | cut -c1-200
done
echo "== black and ruff"
black -q --diff -l 79 $FILES
ruff check --select E,W,F,I,B,UP --ignore E501 $FILES | tail -30
echo "== digests, old and new"
cp old/$P/immigration_gate_cells.py $P/old_cells.py
PYTHONPATH=src:$T python mine/digests.py
rm $P/old_cells.py
echo "== new tests on the old code"
mkdir -p keep; cp $P/immigrant_families.py $P/immigration_gate_cells.py keep/
cp old/$P/immigrant_families.py old/$P/immigration_gate_cells.py $P/
python -m pytest -q -p no:cacheprovider --tb=no -rf $T/test_immigration_gate_cells.py $T/test_immigrant_families.py 2>&1 | grep -E "^FAILED|passed|failed" | cut -c1-190
