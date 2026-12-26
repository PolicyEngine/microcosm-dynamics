export PYTHONPATH=$PWD/src:$PWD
P="python -m pytest -q -p no:cacheprovider -p no:warnings --tb=line -rf"
F="src/populace_dynamics/open_population/living_marriages.py tests/open_population/test_living_marriages.py src/populace_dynamics/joined/yearly_table.py src/populace_dynamics/open_population/marital_merge.py tests/joined/test_yearly_table.py tests/open_population/test_marital_merge.py"
sha256sum $F | cut -c1-12,65-
python -m black --check -l 79 $F 2>&1 | tail -1
python -m ruff check --no-cache --select E,W,F,I,B,UP --ignore E501 --config 'lint.isort.known-first-party=["populace_dynamics"]' $F | tail -1
for f in open_population/test_living_marriages open_population/test_marital_merge joined/test_yearly_table joined/test_run_calendar joined/test_lives_book open_population/test_arrivals open_population/test_relational open_population/test_harness; do
  x=$(ls tests/$f.py 2>/dev/null) || { echo "no $f"; continue; }
  echo "$f: $($P $x 2>&1 | grep -E '^(FAILED|ERROR|[0-9]+ (passed|failed))' | cut -c1-170)"; done
x=$(find tests -name test_outside_spouses.py); echo "$x: $($P $x 2>&1 | tail -1)"
python mine/faults.py | cut -c1-200
