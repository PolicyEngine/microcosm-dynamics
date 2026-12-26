export PYTHONPATH=$PWD/src:$PWD
python -B mine/left.py 2>&1 | cut -c1-200 | head -60
python -B -m pytest -q -p no:cacheprovider --tb=short -W ignore tests/joined/test_year_store.py 2>&1 | tail -3 | cut -c1-200
