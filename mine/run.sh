export PYTHONPATH=$PWD/src:$PWD
M=src/populace_dynamics/open_population/living_marriages.py; T=tests/open_population/test_living_marriages.py
ALL="$M $T src/populace_dynamics/joined/yearly_table.py src/populace_dynamics/open_population/marital_merge.py tests/joined/test_yearly_table.py tests/open_population/test_marital_merge.py"
P="python -m pytest -q -p no:cacheprovider -p no:warnings"
echo "--- black, ruff"; python -m black -q --check -l 79 $ALL; echo "black $?"; python -m black -l 79 --diff -q $ALL | head -60
python -m ruff check --no-cache --select E,W,F,I,B,UP --ignore E501 --config 'lint.isort.known-first-party=["populace_dynamics"]' $ALL | tail -25
echo "--- without the module"; mv $M mine/kept.txt; $P --tb=line $T 2>&1 | tail -4 | cut -c1-250; mv mine/kept.txt $M
echo "--- the new tests"; $P --tb=short --durations=3 $T 2>&1 | grep -v '^[.F]*\s*\[' | tail -110 | cut -c1-220
echo "--- the other tests"
for f in tests/joined/test_*.py $(find tests -name test_outside_spouses.py) tests/open_population/test_marital_merge.py tests/open_population/test_arrivals.py tests/open_population/test_harness.py tests/open_population/test_relational.py; do echo "$f: $($P --tb=line $f 2>&1 | tail -3 | cut -c1-250)"; done
echo "--- kinds of fault"; timeout 200 python mine/sweep.py 2>&1 | tail -12 | cut -c1-900
echo "--- planted faults"; timeout 500 python mine/faults.py 2>&1 | tail -24 | cut -c1-480
