M=src/populace_dynamics/joined/living_homes.py; T=tests/joined/test_living_homes.py
Y="src/populace_dynamics/joined/yearly_table.py tests/joined/test_yearly_table.py"
export PYTHONPATH=$PWD/src:$PWD
echo "--- black, ruff"; python -m black -q --check -l 79 $M $T $Y; echo "black $?"
python -m black -l 79 --diff -q $M $T | cut -c1-120 | head -150
python -m ruff check --no-cache --select E,W,F,I,B,UP --ignore E501 --config 'lint.isort.known-first-party=["populace_dynamics"]' $M $T $Y | tail -25
echo "--- hand tests"
timeout 400 python -m pytest -q -p no:cacheprovider -p no:warnings --tb=short -k "not drawn_towns" $T 2>&1 | tail -70 | cut -c1-200
echo "--- drawn towns"
timeout 400 python -m pytest -q -p no:cacheprovider -p no:warnings --tb=short --maxfail=3 --durations=2 -k drawn_towns $T 2>&1 | tail -45 | cut -c1-200
echo "--- the other files"
timeout 300 python -m pytest -q -p no:cacheprovider -p no:warnings --tb=line --ignore=$T tests/joined 2>&1 | tail -8 | cut -c1-200
echo "--- odd inputs"; timeout 100 python mine/sweep.py 2>&1 | cut -c1-170 | tail -90
