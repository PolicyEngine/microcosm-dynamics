export PYTHONPATH=$PWD/src:$PWD
M=src/populace_dynamics/open_population/coming_of_age.py; T=tests/open_population/test_coming_of_age.py
P="python -B -m pytest -q -p no:cacheprovider --tb=short"
echo "-- without the module"; mv $M mine/module.txt; $P $T 2>&1 | tail -4 | cut -c1-200; mv mine/module.txt $M
echo "-- with it"; $P $T --durations=6 2>&1 | tail -70 | cut -c1-200
echo "-- plain path"; PYTHONPATH=src $P $T -k first_year_in 2>&1 | tail -3 | cut -c1-200
for f in tests/joined/test_*.py tests/test_claiming_by_month*.py tests/test_di_entitlement_domains.py tests/test_m6_engine_di_entitlement.py tests/*entrant*.py tests/open_population/test_*.py; do
  [ -f "$f" ] && [ "$f" != "$T" ] && echo "$f: $(timeout 150 $P $f 2>&1 | tail -1 | cut -c1-150)"; done
F="$M $T src/populace_dynamics/joined/yearly_table.py tests/joined/test_yearly_table.py"
echo "-- Black"; python -m black -q --diff -l 79 $F | grep '^[+-]' | head -60
echo "-- Ruff"; python -m ruff check --no-cache --output-format concise --select E,W,F,I,B,UP --ignore E501 --config 'lint.isort.known-first-party=["populace_dynamics"]' $F | tail -15
echo "-- sweep"; timeout 200 python -B mine/sweep.py 2>&1 | tail -30 | cut -c1-260
echo "-- faults"; timeout 420 python -B mine/faults.py 2>&1 | cut -c1-420
