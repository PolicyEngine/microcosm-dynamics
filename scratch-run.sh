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
R=src/populace_dynamics/benefit_rules.py; A=tests/test_benefit_rules.py; G=tests/test_old_benefit_rules.py
cp mine/support.py tests/track_b_gross_benefit_support.py; touch tests/__init__.py
cp mine/ret_params.py src/populace_dynamics/track_b/ret_params.py
K="not no_new_user and not has_an_argument"; P="python -m pytest -q -p no:cacheprovider"
echo "== the code as sent"
for t in $A $G; do $P --tb=short -k "$K" $t | tail -30 | cut -c1-200; done
black -q --check --diff -l 79 $R $A $G | head -40; black -q --check -l 79 $R $A $G; echo black $?
ruff check --select E,W,F,I,B,UP --ignore E501 $R $A $G | tail -20
python mine/cases.py | grep -v "^as wanted"
python mine/more.py | grep -v "^as wanted" | grep -E '^(1915|more|DIFFERS [^g])|DIFFERS guard .(from|import a as|for)|Error' | cut -c1-300
echo "== the reviewed code with today's tests, the new word left out"
mkdir keep; cp $R $A keep/; cp old/$R $R; grep -v "death_month_known=known," keep/test_benefit_rules.py > $A
$P --tb=no -rfE $A | grep -E "^(FAILED|ERROR)|passed|failed" | cut -c1-170
cp keep/benefit_rules.py $R; cp keep/test_benefit_rules.py $A
python mine/faults.py
