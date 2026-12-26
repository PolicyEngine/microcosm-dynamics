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
Q="python -m pytest -q -p no:cacheprovider --tb=line"
C=$D/columns.py
echo "== files under src that differ from the reviewed ones"
for f in $D/*.py; do cmp -s $f old/$f || echo $f; done
sha256sum $D/*.py | cut -c1-16,65-
echo "== format"
black -q --check -l 79 $C $T/*.py; echo "black $?"
black -q --diff -l 79 $C $T/*.py | grep -E '^[-+]' | head -40
ruff check --select E,W,F,I,B,UP --ignore E501 $C $T | tail -15
echo "== new tests, new code"
$Q $T/test_from_2024_third_review.py $T/test_from_2024_paid_for_a_child.py $T/test_from_2024_reasons.py 2>&1 | grep -vE '^\.+' | tail -40 | cut -c1-300
echo "== new tests, old code"
cp $C keep.py; cp old/$C $C
$Q --tb=no -rf $T/test_from_2024_third_review.py $T/test_from_2024_paid_for_a_child.py 2>&1 | grep -E "^FAILED|passed|failed" | cut -c1-190
timeout 300 python mine/same.py > old.txt 2>&1
cp keep.py $C
echo "== same tables with both"
timeout 300 python mine/same.py > new.txt 2>&1
cmp old.txt new.txt && echo same; tail -8 new.txt
echo "== busy homes"
cp old/$C old_columns.py
timeout 400 python mine/busy.py 2>&1 | tail -60
echo "== every test file"
for f in $T/test_*.py; do echo "$(basename $f) $($Q $f 2>&1 | tail -1)"; done
