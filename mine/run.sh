M=src/populace_dynamics/joined/living_homes.py; T=tests/joined/test_living_homes.py
YS=src/populace_dynamics/joined/yearly_table.py; YT=tests/joined/test_yearly_table.py
export PYTHONPATH=$PWD/src:$PWD
Q="python -m pytest -q -p no:cacheprovider -p no:warnings"
echo "--- black, ruff"; python -m black -q --check -l 79 $M $T $YS $YT; echo "black $?"
python -m black -l 79 --diff -q $M $T $YS $YT | cut -c1-120 | head -40
python -m ruff check --no-cache --select E,W,F,I,B,UP --ignore E501 --config 'lint.isort.known-first-party=["populace_dynamics"]' $M $T $YS $YT | tail -12
echo "--- the piece's tests"
timeout 300 $Q --tb=short -k "not drawn_towns" $T 2>&1 | tail -20 | cut -c1-200
timeout 500 $Q --tb=short --maxfail=4 --durations=2 -k drawn_towns $T 2>&1 | tail -60 | cut -c1-200
echo "--- the tables without the check of the family's number"
sed -i.keep 's/, "family_id"//' $YS
$Q --tb=no -rf -k below_0 $YT 2>&1 | tail -3 | cut -c1-200
mv $YS.keep $YS
echo "--- faults"; timeout 600 python mine/plant.py 2>&1 | cut -c1-430
