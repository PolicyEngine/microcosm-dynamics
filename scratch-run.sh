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
S=src/populace_dynamics/income_resources/ssi
T=tests/income_resources
echo "--- probe"; timeout 500 python mine/probe.py 2>&1 | tail -45
echo "--- new tests on the code as it is"
cat mine/extra_accounts.py >> $T/test_ssi_account_values.py
cat mine/extra_status.py >> $T/test_ssi_person_status.py
timeout 300 python -m pytest -q -p no:cacheprovider --tb=line $T/test_ssi_account_values.py $T/test_ssi_person_status.py 2>&1 | tail -12
