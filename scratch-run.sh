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
export PYTHONPATH=src:.:mine/standin
T=tests/joined/test_pay_start_2024.py
F="src/populace_dynamics/joined/pay_start_2024.py scripts/fit_pay_law_2024.py $T"
sha256sum $F; sha256sum $F > before.txt
python -m black -q --check -l 79 $F; echo "black $?"
python -m ruff check --no-cache --select E,W,F,I,B,UP --ignore E501 --config 'lint.isort.known-first-party=["populace_dynamics"]' $F > ruff.txt; echo "ruff $?"; tail -12 ruff.txt
echo "== planted faults"; python mine/faults.py 2>&1 | cut -c1-170
sha256sum -c before.txt
echo "== whole runs against a separate book"; python mine/oracle.py 5000 60 2>&1 | tail -2 | cut -c1-300
echo "== all tests"; python -m pytest -q -p no:cacheprovider -p no:xdist -p no:warnings --tb=short -rs $T 2>&1 | tail -30
