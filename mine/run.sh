export PYTHONPATH=$PWD/src:$PWD
M=src/populace_dynamics/open_population/coming_of_age.py; T=tests/open_population/test_coming_of_age.py
P="python -B -m pytest -q -p no:cacheprovider --tb=short"
$P $T 2>&1 | tail -12 | cut -c1-200
F="$M $T src/populace_dynamics/joined/yearly_table.py tests/joined/test_yearly_table.py"
echo "$(PYTHONPATH=src $P tests/joined/test_yearly_table.py 2>&1 | tail -1)"
echo "-- Black"; python -m black -q --diff -l 79 $F | grep '^[+-]' | head -30
echo "-- Ruff"; python -m ruff check --no-cache --output-format concise --select E,W,F,I,B,UP --ignore E501 --config 'lint.isort.known-first-party=["populace_dynamics"]' $F | tail -15
sha256sum $M $T
