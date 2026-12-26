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
M=src/populace_dynamics/open_population/origins.py; T=tests/open_population/test_origins.py
F="$M $T src/populace_dynamics/joined/yearly_table.py tests/joined/test_yearly_table.py"
echo "--- black, ruff"; python -m black -q --check -l 79 $F; echo "black $?"
python -m black -l 79 --diff -q $F | head -60
python -m ruff check --no-cache --select E,W,F,I,B,UP --ignore E501 --config 'lint.isort.known-first-party=["populace_dynamics"]' $F | tail -15
export PYTHONPATH=$PWD/src:$PWD
echo "--- origins"
python -m pytest -q -p no:cacheprovider --tb=short -rs --durations=6 $T 2>&1 | grep -v '^\.*\s*\[' | tail -120 | cut -c1-220
echo "--- joined and open_population, file by file"
for f in tests/joined/test_*.py tests/open_population/test_*.py; do echo "$f: $(timeout 300 python -m pytest -q -p no:cacheprovider --tb=line $f 2>&1 | tail -1)"; done
echo "--- odd inputs"; timeout 120 python mine/sweep.py 2>&1 | tail -40 | cut -c1-220
