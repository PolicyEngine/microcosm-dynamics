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
