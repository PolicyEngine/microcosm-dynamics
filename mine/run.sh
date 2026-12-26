export PYTHONPATH=$PWD/src:$PWD
M=src/populace_dynamics/open_population/living_marriages.py; T=tests/open_population/test_living_marriages.py
ALL="$M $T src/populace_dynamics/joined/yearly_table.py src/populace_dynamics/open_population/marital_merge.py tests/joined/test_yearly_table.py tests/open_population/test_marital_merge.py"
P="python -m pytest -q -p no:cacheprovider -p no:warnings"
echo "--- black, ruff"; python -m black -q --check -l 79 $ALL; echo "black $?"; python -m black -l 79 --diff -q $ALL | head -60
python -m ruff check --no-cache --select E,W,F,I,B,UP --ignore E501 --config 'lint.isort.known-first-party=["populace_dynamics"]' $ALL | tail -25
echo "--- the new tests"; $P --tb=short $T 2>&1 | grep -v '^[.F]*\s*\[' | tail -60 | cut -c1-220
echo "--- the other tests"
for f in tests/open_population/test_marital_merge.py tests/joined/test_yearly_table.py tests/open_population/test_newborn.py tests/open_population/test_live_fertility.py tests/open_population/test_stream_injection.py tests/test_aligned_run.py; do echo "$f:"; timeout 240 $P --tb=line -rf $f 2>&1 | grep -E '^(FAILED|ERROR|[0-9]+ (passed|failed))' | tail -8 | cut -c1-250; done
echo "--- the first test alone"; $P --tb=short $T -k test_the_village_in_2026 2>&1 | tail -1
