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
FILES="$S/account_values.py $S/person_status.py $T/test_ssi_account_values.py $T/test_ssi_person_status.py"
echo "--- style"; black -q --diff -l 79 $FILES | head -40; black -q --check -l 79 $FILES && echo black ok
ruff check --no-cache --select E,W,F,I,B,UP --ignore E501 --config 'lint.isort.known-first-party=["populace_dynamics"]' $FILES | tail -12
echo "--- tests"
for t in $T/test_*.py; do echo "$t: $(timeout 400 python -m pytest -q -p no:cacheprovider --tb=short $t 2>&1 | tail -1)"; done
echo "--- before"; python mine/before.py
echo "--- probe"; timeout 200 python mine/probe.py 2>&1 | head -3
echo "--- faults"
timeout 500 python mine/faults_one.py | grep -E 'MISSED|NOT PLANTED|caught'
timeout 300 python mine/faults_two.py | grep -E 'MISSED|NOT PLANTED|caught|:'
