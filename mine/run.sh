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
