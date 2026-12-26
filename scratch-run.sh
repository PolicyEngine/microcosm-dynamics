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
echo "--- black"; black -q --check -l 79 $FILES || black -q --diff -l 79 $FILES | grep '^[+-]' | head -60
echo "--- ruff"; ruff check --select E,W,F,I,B,UP --ignore E501 $FILES | tail -15
echo "--- new"; python -m pytest -q --no-header -k "$K" --durations=4 tests/test_benefit_rules.py tests/test_old_benefit_rules.py tests/test_projected_deaths_check.py tests/test_disabled_worker_deaths_check.py 2>&1 | grep -v '^\.' | grep -E '^(E  |FAILED|ERROR|[0-9]+ |[0-9.]+s|=)' | cut -c1-220 | tail -60
echo "--- strangers here"; python - <<'P'
from tests import test_old_benefit_rules as t
print(t._household_strangers(t._trees()))
P
echo "--- new tests on the old code"
for m in benefit_rules projected_deaths_check disabled_worker_deaths_check; do cp src/populace_dynamics/$m.py mine/$m.keep; cp old/src/populace_dynamics/$m.py src/populace_dynamics/$m.py; done
for t in benefit_rules projected_deaths_check disabled_worker_deaths_check; do echo "$t"; python -m pytest -q --no-header tests/test_$t.py 2>&1 | grep -E '^FAILED|^ERROR|passed|failed' | sed -E 's/^(FAILED|ERROR) [^:]*::([a-zA-Z0-9_]*).*/\2/' | sort | uniq -c | cut -c1-120 | tail -40; done
for m in benefit_rules projected_deaths_check disabled_worker_deaths_check; do cp mine/$m.keep src/populace_dynamics/$m.py; done
echo "--- faults"; timeout 700 python mine/faults.py
