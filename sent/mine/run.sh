# All tests, the eleven families before and after, small drawn books, and one planted fault at a time.
date -u
mkdir -p old/joined_run_invented
cp mine/before/*.py old/joined_run_invented/
timeout 600 python -m pytest tests/test_joined_run_invented.py -q --tb=short -p no:cacheprovider --durations=6 > tests.txt 2>&1 &
(timeout 400 python mine/one.py old old; timeout 400 python scripts/joined_run_invented/run.py; echo "run exit $?") > old.txt 2>&1 &
timeout 400 python mine/one.py scripts new > new.txt 2>&1 &
timeout 450 python mine/drawn.py > drawn.txt 2>&1 &
wait
echo "--- all tests"
grep -E "^(FAILED|ERROR|E  )" tests.txt | cut -c1-200 | head -40
tail -9 tests.txt
echo "--- before and after"
cat new.txt | tail -3
timeout 60 python mine/tables.py 2>&1 | tail -40
echo "--- the program"
grep -vE "^ +[0-9]+ +(changed|today)" old.txt | cut -c1-160
grep -E "^ +(91|111) " old.txt | cut -c1-200
echo "--- drawn books"
tail -5 drawn.txt | cut -c1-1200
echo "--- Black and Ruff"
black --line-length 79 --check scripts/joined_run_invented tests/test_joined_run_invented.py 2>&1 | tail -2
ruff check --no-cache --isolated --select E,W,F,I,B,UP --ignore E501 --line-length 79 --config 'lint.isort.known-first-party=["populace_dynamics"]' scripts/joined_run_invented tests/test_joined_run_invented.py | tail -3
date -u
echo "--- faults"
timeout 660 python -u mine/faults.py 2>&1 | cut -c1-190
date -u
