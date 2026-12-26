M=src/populace_dynamics/joined/living_homes.py; T=tests/joined/test_living_homes.py
YS=src/populace_dynamics/joined/yearly_table.py; YT=tests/joined/test_yearly_table.py
export PYTHONPATH=$PWD/src:$PWD
Q="python -m pytest -q -p no:cacheprovider -p no:warnings"
python -m black -q --check -l 79 $M $T $YS $YT; echo "black $?"; python -m black -l 79 --diff -q $M $T | head -30
python -m ruff check --no-cache --select E,W,F,I,B,UP --ignore E501 --config 'lint.isort.known-first-party=["populace_dynamics"]' $M $T $YS $YT | tail -12
timeout 200 $Q --tb=short -k "not drawn_towns" $T 2>&1 | tail -25 | cut -c1-200
timeout 200 python mine/speed.py 2>&1 | tail -3
echo "--- faults"; timeout 500 python mine/faults.py 2>&1 | cut -c1-200
git diff --stat 2>/dev/null | tail -1 
echo "--- all"; timeout 400 $Q --tb=short $T 2>&1 | tail -3 | cut -c1-200
timeout 200 $Q --tb=short $YT 2>&1 | tail -3 | cut -c1-200
timeout 300 $Q --tb=line --ignore=$T --ignore=$YT tests/joined 2>&1 | tail -4 | cut -c1-200
