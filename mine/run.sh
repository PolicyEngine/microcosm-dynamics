S=src/populace_dynamics/open_population
T=tests/open_population
A="$S/national_start.py $S/joint_run.py $T/test_national_start.py $T/test_joint_run.py"
black --version; black -q --diff -l 79 $A | head -60
black -q --check -l 79 $A && echo black ok
ruff check --select E,W,F,I,B,UP --ignore E501 $A | tail -30
awk 'length > 79 {print FILENAME": "FNR}' $A
for f in national_start joint_run; do
  timeout 420 python -m pytest -q -p no:cacheprovider $T/test_$f.py -x --maxfail=12 --tb=short 2>&1 | grep -v "^\.*  *\[" | tail -60
done
echo "=== new tests on the old code"
cp old/$S/national_start.py $S/national_start.py; cp old/$S/joint_run.py $S/joint_run.py
for f in national_start joint_run; do
  timeout 300 python -m pytest -q -p no:cacheprovider $T/test_$f.py --tb=no 2>&1 | grep -E "^FAILED|^ERROR|passed|failed" | cut -c1-170 | tail -70
done
