set -u
black --line-length 79 --check scripts tests 2>&1 | tail -1
ruff check --no-cache --isolated --select E,W,F,I,B,UP --ignore E501 --line-length 79 --config 'lint.isort.known-first-party=["populace_dynamics"]' scripts tests; echo "ruff $?"
echo "== the tests"
python -B -m pytest -q -p no:cacheprovider --tb=short --durations=3 tests 2>&1 | tail -60 | cut -c1-200
echo "== the output"
python -B mine/old/scripts/joined_run_invented/run.py > mine/older.txt; echo "older $?"
python -B scripts/joined_run_invented/run.py > mine/newer.txt; echo "newer $?"
diff mine/older.txt mine/newer.txt
echo "== the rows"
python -B mine/rows.py mine/old/scripts older; python -B mine/rows.py scripts newer
for law in today changed again; do for table in paid outcomes records; do
  echo "$law $table $(sha256sum < mine/newer-$law-$table.csv | cut -c1-16) $(wc -l < mine/newer-$law-$table.csv) lines, different: $(diff mine/older-$law-$table.csv mine/newer-$law-$table.csv | grep -c '^[<>]')"
  diff mine/older-$law-$table.csv mine/newer-$law-$table.csv | head -4
done; done
echo "== the tests on the older program"
python -B mine/on_old.py 2>&1 | grep -E "^(PASSED|FAILED)|failed|exit" | sed 's/.*test_joined_run_invented.py:://' | cut -c1-150
echo "== edits"
python -B mine/edits.py 0 99
