export PYTHONPATH=$PWD/src:$PWD
P="python -m pytest -q -p no:cacheprovider -p no:warnings"
echo "--- cases by hand"; python mine/hand.py 2>&1 | tail -20 | cut -c1-260
echo "--- planted faults"; timeout 500 python mine/faults.py 2>&1 | tail -12 | cut -c1-300
two() { for f in tests/joined/test_lives_book.py tests/open_population/test_stream_injection.py; do $P --tb=line -rf $f 2>&1 | grep -E '^(FAILED|ERROR|[0-9]+ (passed|failed))' | cut -c1-200; done; }
echo "--- two older files, with this piece"; two
python mine/before.py
echo "--- the same without this piece"; two
