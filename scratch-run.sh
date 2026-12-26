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
M=src/populace_dynamics/track_b/ret_years.py
T=tests/test_track_b_ret_years.py
python mine/standin.py
black -q --check -l 79 $M $T; echo "black $?"
cp $M new.py; cp $T newtest.py
echo "--- the old tests on the old module"
cp old/$M $M; cp old/$T $T
python -m pytest -q -p no:cacheprovider $T 2>&1 | grep -E "^(FAILED|ERROR|E  )|passed|failed" | cut -c1-200 | tail -20
echo "--- the new tests on the old module"
cp newtest.py $T
python -m pytest -q -p no:cacheprovider $T 2>&1 | grep -E "^(FAILED|ERROR)|passed|failed" | cut -c1-170 | tail -60
echo "--- the old tests on the new module"
cp new.py $M; cp old/$T $T
python -m pytest -q -p no:cacheprovider $T 2>&1 | grep -E "^(FAILED|ERROR)|passed|failed" | cut -c1-230 | tail -30
echo "--- the new tests on the new module"
cp newtest.py $T
time python -m pytest -q -p no:cacheprovider $T 2>&1 | grep -E "^(FAILED|ERROR|E  )|passed|failed" | cut -c1-260 | tail -70
