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
M=src/populace_dynamics/joined/living_homes.py; T=tests/joined/test_living_homes.py
Y="src/populace_dynamics/joined/yearly_table.py tests/joined/test_yearly_table.py"
export PYTHONPATH=$PWD/src:$PWD
echo "--- black, ruff"; python -m black -q --check -l 79 $M $T $Y; echo "black $?"
python -m black -l 79 --diff -q $M $T | cut -c1-120 | head -150
python -m ruff check --no-cache --select E,W,F,I,B,UP --ignore E501 --config 'lint.isort.known-first-party=["populace_dynamics"]' $M $T $Y | tail -25
echo "--- hand tests"
timeout 400 python -m pytest -q -p no:cacheprovider -p no:warnings --tb=short -k "not drawn_towns" $T 2>&1 | tail -70 | cut -c1-200
echo "--- drawn towns"
timeout 400 python -m pytest -q -p no:cacheprovider -p no:warnings --tb=short --maxfail=3 --durations=2 -k drawn_towns $T 2>&1 | tail -45 | cut -c1-200
echo "--- the other files"
timeout 300 python -m pytest -q -p no:cacheprovider -p no:warnings --tb=line --ignore=$T tests/joined 2>&1 | tail -8 | cut -c1-200
echo "--- odd inputs"; timeout 100 python mine/sweep.py 2>&1 | cut -c1-170 | tail -90
