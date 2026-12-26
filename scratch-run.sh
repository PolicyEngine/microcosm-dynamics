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
FILES="src/populace_dynamics/benefit_rules.py src/populace_dynamics/projected_deaths_check.py src/populace_dynamics/disabled_worker_deaths_check.py tests/test_benefit_rules.py tests/test_old_benefit_rules.py tests/test_projected_deaths_check.py tests/test_disabled_worker_deaths_check.py scripts/report_disabled_worker_deaths.py"
K="not test_no_new_user and not test_the_helper_has_an_argument"
echo "--- black"; black -q --check -l 79 $FILES && echo clean || black -q --diff -l 79 $FILES | grep '^[+-]' | head -40
echo "--- ruff"; ruff check --select E,W,F,I,B,UP --ignore E501 $FILES | tail -5
for t in benefit_rules old_benefit_rules projected_deaths_check disabled_worker_deaths_check; do echo "$t"; python -m pytest -q --no-header -k "$K" tests/test_$t.py 2>&1 | grep -E '^(E  |FAILED|ERROR)|passed|failed' | cut -c1-200 | tail -20; done
echo "--- extra cases"; cp mine/test_probe.py tests/test_probe.py
python -m pytest -q --no-header -rP tests/test_probe.py 2>&1 | grep -E '^(E  |FAILED|ERROR|COUPLES)|passed|failed' | cut -c1-220 | tail -40
echo "--- which functions of the new tests pass on the old code"
mkdir keep; cp -r src keep/src
for m in benefit_rules projected_deaths_check disabled_worker_deaths_check; do cp old/src/populace_dynamics/$m.py src/populace_dynamics/$m.py; done
for t in projected_deaths_check disabled_worker_deaths_check benefit_rules; do echo "$t"; python -m pytest -q --no-header tests/test_$t.py 2>&1 | grep -E '^FAILED|^ERROR|passed|failed' | sed -E 's/^(FAILED|ERROR) [^:]*::([A-Za-z0-9_]+).*/\2/' | sort | uniq -c | head -90; done
rm -r src; mv keep/src src
echo "--- faults"; timeout 700 python mine/faults.py
