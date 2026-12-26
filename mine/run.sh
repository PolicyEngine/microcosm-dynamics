export PYTHONPATH=$PWD/src:$PWD
mkdir -p logs
echo "--- the ten known failures: why"
timeout 500 python -m pytest -q -p no:cacheprovider --tb=line tests/open_population/test_stream_injection.py $(find tests -name 'test_*pension_cola*.py' -o -name 'test_*track_a_inputs*.py' -o -name 'test_*invented_smoke*.py' -o -name 'test_*rank_refresh*.py') 2>&1 | grep -E "^(FAILED|E  |[0-9]+ (failed|passed))|Error" | cut -c1-260 | sort -u | head -34
echo "--- own cases"
cp mine/test_zz_mine.py tests/open_population/test_zz_mine.py
timeout 300 python -m pytest -q -p no:cacheprovider --tb=short -rP tests/open_population/test_zz_mine.py 2>&1 | grep -vE "^$|Captured|^___" | cut -c1-200 | tail -90
rm tests/open_population/test_zz_mine.py
echo "--- faults"
timeout 500 python mine/faults.py
