export PYTHONPATH=$PWD/src:$PWD
echo "--- faults"; timeout 700 python mine/faults.py 2>&1 | cut -c1-200
YS=src/populace_dynamics/joined/yearly_table.py
ls old/$YS && cp old/$YS $YS && python -m pytest -q -p no:cacheprovider -p no:warnings --tb=no -rf -k knows_nothing_of tests/joined/test_lives_book.py | tail -3 | cut -c1-200
