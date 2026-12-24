date -u
mkdir -p old/joined_run_invented
cp mine/before/*.py old/joined_run_invented/
timeout 420 python -m pytest tests/test_joined_run_invented.py -q --tb=short -p no:cacheprovider > tests.txt 2>&1 &
(timeout 300 python mine/tables.py old old; timeout 300 python mine/tables.py scripts new) > made.txt 2>&1 &
timeout 300 python mine/compare.py 10000 3600 240 > compare.txt 2>&1 &
wait
echo "--- all tests"
grep -E "^(FAILED|ERROR|E  )" tests.txt | cut -c1-200 | head -20
tail -2 tests.txt
echo "--- before and after"
cat made.txt | tail -3
python mine/tables.py
echo "--- drawn books"
tail -40 compare.txt | cut -c1-500
echo "--- families by hand"
python mine/cases.py | cut -c1-300
echo "--- Black and Ruff"
black --line-length 79 --check scripts/joined_run_invented tests/test_joined_run_invented.py 2>&1 | tail -2
ruff check --no-cache --isolated --select E,W,F,I,B,UP --ignore E501 --line-length 79 --config 'lint.isort.known-first-party=["populace_dynamics"]' scripts/joined_run_invented tests/test_joined_run_invented.py | tail -3
date -u
