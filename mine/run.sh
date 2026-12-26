M=src/populace_dynamics/joined/living_homes.py; T=tests/joined/test_living_homes.py
export PYTHONPATH=$PWD/src:$PWD
timeout 200 python -m pytest -q -p no:cacheprovider -p no:warnings --tb=short -k "not drawn_towns" $T 2>&1 | tail -5 | cut -c1-200
echo "--- second way"; timeout 480 python mine/ref.py 2>&1 | tail -20 | cut -c1-600
echo "--- faults"; timeout 400 python mine/faults.py 2>&1 | cut -c1-200
