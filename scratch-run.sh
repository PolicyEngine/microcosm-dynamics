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
A="tests/test_career_coverage.py tests/test_old_careers.py tests/test_pay_state.py tests/test_wage_path.py"
G=tests/group_breakdowns/test_respondents.py
M="src/populace_dynamics/career_coverage.py src/populace_dynamics/estimates/cola_age_profile.py src/populace_dynamics/estimates/group_breakdown.py src/populace_dynamics/group_breakdowns/respondents.py"
black -q --diff -l 79 $A $G $M | grep -E '^[-+ @]' | head -60
ruff check --select E,W,F,I,B,UP --ignore E501 $A $G $M | tail -20
python mine/stub.py
Q="python -m pytest -q -p no:cacheprovider"
echo "--- new"; python mine/dump.py
$Q --tb=short $A 2>&1 | grep -vE '^\.+ ' | tail -40
timeout 400 $Q --tb=short --durations=6 $G 2>&1 | grep -vE '^\.+ ' | tail -70
echo "--- old"
mkdir keep; for f in $M; do cp $f keep/$(basename $f); cp old/$f $f; done
python mine/dump.py
$Q --tb=no $A 2>&1 | grep -E '^FAILED|passed|failed' | sed 's/ - .*//' | cut -c1-140 | head -30
timeout 400 $Q --tb=no $G 2>&1 | grep -E '^FAILED|passed|failed' | sed -e 's/ - .*//' -e 's/\[.*//' | sort | uniq -c | cut -c1-140 | head -40
