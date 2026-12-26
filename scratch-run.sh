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
S=src/populace_dynamics
M="$S/career_coverage.py $S/pay_state.py $S/wage_path.py $S/estimates/cola_age_profile.py $S/estimates/group_breakdown.py $S/group_breakdowns/respondents.py"
black -q --check -l 79 $A $G $M && echo "black clean"
ruff check --select E,W,F,I,B,UP --ignore E501 $A $G $M | tail -20
python mine/stub.py | tail -2
for t in $A $G; do echo "$t: $(python -m pytest -q -p no:cacheprovider --tb=no $t 2>&1 | tail -1)"; done
python mine/dump.py > new.txt
cp -r src keep
for p in career_coverage.py estimates/cola_age_profile.py estimates/group_breakdown.py group_breakdowns/respondents.py; do cp old/src/populace_dynamics/$p src/populace_dynamics/$p; done
python mine/dump.py > old.txt
python -m pytest -q -p no:cacheprovider --tb=no $G 2>&1 | tail -1
rm -r src; mv keep src
echo "old and new code, tables without source ids:"; diff <(head -3 old.txt) <(head -3 new.txt) && echo "same bytes"
python mine/probe.py 2>&1 | tail -40
python mine/faults.py
