R=src/populace_dynamics/benefit_rules.py; A=tests/test_benefit_rules.py; G=tests/test_old_benefit_rules.py
cp mine/support.py tests/track_b_gross_benefit_support.py; touch tests/__init__.py
cp mine/ret_params.py src/populace_dynamics/track_b/ret_params.py
K="not no_new_user and not has_an_argument"
P="python -m pytest -q --tb=no -p no:cacheprovider"
mkdir keep; cp $R $A $G keep/
echo "== new code, new tests"
for t in $A $G; do python -m pytest -q --tb=short -p no:cacheprovider -k "$K" $t | tail -40 | cut -c1-200; done
echo "== old code, old tests"
cp old/$R $R; cp old/$A $A; cp old/$G $G
for t in $A $G; do $P -k "$K" $t | tail -1; done
echo "== old code, new tests, the new word left out"
grep -v "death_month_known=known," keep/test_benefit_rules.py > $A
$P -rfE $A | grep -E "^(FAILED|ERROR)|passed|failed" | cut -c30-260
cp keep/benefit_rules.py $R; cp keep/test_benefit_rules.py $A; cp keep/test_old_benefit_rules.py $G
echo "== form"
black -q --check -l 79 $R $A $G; echo black $?
ruff check --select E,W,F,I,B,UP --ignore E501 $R $A $G | tail -30
echo "== planted modules"
python mine/scan.py old/$G $G
echo "== faults"
python mine/faults.py
