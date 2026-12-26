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
black --version; black -q --check -l 79 $M $T; echo "black $?"
ruff check --select E,W,F,I,B,UP --ignore E501 $M $T | tail -15
python -m pytest -q -p no:cacheprovider $T 2>&1 | grep -E "^(FAILED|ERROR|E  )|passed|failed" | cut -c1-260 | tail -70
cp $M new.py
cp old/$M $M
echo "--- new tests on the old module"
python -m pytest -q -p no:cacheprovider $T 2>&1 | grep -E "^(FAILED|ERROR)|passed|failed" | cut -c1-150 | tail -60
cp new.py $M
