S=src/populace_dynamics/open_population
T=tests/open_population
A="$S/national_start.py $S/joint_run.py $T/test_national_start.py $T/test_joint_run.py"
black -q --diff -l 79 $A | head -40
black -q --check -l 79 $A && echo black ok
ruff check --select E,W,F,I,B,UP --ignore E501 $A | tail -30
for f in national_start joint_run; do
  timeout 420 python -m pytest -q -p no:cacheprovider $T/test_$f.py --maxfail=12 --tb=short --durations=4 2>&1 | grep -v "^\.*  *\[" | tail -40 | cut -c1-200
done
echo "=== planted faults"
timeout 840 python mine/faults.py 2>&1 | cut -c1-420
