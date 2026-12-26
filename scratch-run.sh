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
K="not no_new_user and not has_an_argument"
P="python -m pytest -q --tb=no -p no:cacheprovider"
mkdir keep; cp $R $A $G keep/
echo "== old code, old tests"
cp old/$R $R; cp old/$A $A; cp old/$G $G
for t in $A $G; do $P -k "$K" $t | tail -3; done
echo "== old code, new tests"
cp keep/test_benefit_rules.py $A
$P -rfE $A | grep -E "^(FAILED|ERROR)|passed|failed" | cut -c1-150
echo "== new guard cases on the old guard"
python - <<'EOP'
import ast
def part(text):
    node = next(n for n in ast.parse(text).body if getattr(n, "name", "") == "_without_a_span")
    return ast.get_source_segment(text, node)
new = open("keep/test_old_benefit_rules.py").read(); old = open("old/tests/test_old_benefit_rules.py").read()
open("tests/test_old_benefit_rules.py", "w").write(new.replace(part(new), part(old)))
EOP
$P -rfE -k "$K" $G | grep -E "^(FAILED|ERROR)|passed|failed" | cut -c1-190
cp keep/benefit_rules.py $R; cp keep/test_benefit_rules.py $A; cp keep/test_old_benefit_rules.py $G
echo "== new code, new tests"
for t in $A $G; do python -m pytest -q --tb=short -p no:cacheprovider -k "$K" $t | tail -25; done
echo "== form"
black -q --check -l 79 $R $A $G; echo black $?
black -q --diff -l 79 $R $A $G | head -60
ruff check --select E,W,F,I,B,UP --ignore E501 $R $A $G | tail -30
echo "== planted modules"
python mine/scan.py old/$G $G
echo "== faults"
python mine/faults.py
