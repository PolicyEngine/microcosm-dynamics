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
T=tests/group_breakdowns/test_respondents.py
S=src/populace_dynamics
M="$S/estimates/cola_age_profile.py $S/estimates/group_breakdown.py $S/group_breakdowns/respondents.py"
black -q --diff -l 79 $T $M | grep -E '^[-+@]' | head -40
ruff check --select E,W,F,I,B,UP --ignore E501 $T $M | tail -20
python mine/stub.py | tail -1
python -m pytest -q -p no:cacheprovider --tb=short $T 2>&1 | grep -vE '^\.+ ' | tail -40 | cut -c1-200
mkdir keep; for f in $M; do cp $f keep/$(basename $f); done
python mine/dump.py new.json
G=$S/estimates/group_breakdown.py
sed -i 's/^        total = math.fsum(values.tolist())$/        total = math.fsum(values.tolist()) * (1 + 2**-51)/' $G
cmp -s $G keep/group_breakdown.py && echo "control not planted"
python mine/dump.py moved.json
for f in $M; do cp old/$f $f; done
python mine/dump.py old.json
python mine/same.py old.json new.json
echo "--- control: every weighted sum of the group tables moves in its last digit"
python mine/same.py old.json moved.json
for f in $M; do cp keep/$(basename $f) $f; done
python mine/faults.py
