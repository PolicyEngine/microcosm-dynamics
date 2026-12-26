export PYTHONPATH=$PWD/src:$PWD
M=src/populace_dynamics/open_population/coming_of_age.py; T=tests/open_population/test_coming_of_age.py
P="python -B -m pytest -q -p no:cacheprovider --tb=short"
sha256sum $M $T | cut -c1-90
for f in $T tests/joined/test_yearly_table.py tests/joined/test_run_calendar.py tests/test_claiming_by_month.py tests/test_di_entitlement_domains.py tests/test_m6_engine_di_entitlement.py tests/test_entrant_domains.py tests/open_population/test_live_fertility.py; do echo "$f: $($P $f 2>&1 | tail -1 | cut -c1-150)"; done
F="$M $T src/populace_dynamics/joined/yearly_table.py tests/joined/test_yearly_table.py"
echo "-- Black"; python -m black -q --check -l 79 $F && echo clean
echo "-- Ruff"; python -m ruff check --no-cache --output-format concise --select E,W,F,I,B,UP --ignore E501 --config 'lint.isort.known-first-party=["populace_dynamics"]' $F | tail -15
echo "-- sweep"; python -B mine/sweep.py 2>&1 | tail -12 | cut -c1-260
echo "-- faults"; timeout 600 python -B mine/faults.py 2>&1 | cut -c1-260
sha256sum $M $T | cut -c1-90
