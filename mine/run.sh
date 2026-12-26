export PYTHONPATH=$PWD/src:$PWD
F="src/populace_dynamics/joined/year_store.py src/populace_dynamics/open_population/harness.py tests/joined/test_year_store.py tests/open_population/test_stream_injection.py"
python -B mine/left.py 2>&1 | cut -c1-200 | head -60
for f in tests/joined/test_run_calendar.py tests/joined/test_yearly_table.py tests/joined/test_lives_book.py tests/joined/test_year_store.py tests/open_population/test_stream_injection.py; do echo $f; done | timeout 900 xargs -P 4 -I{} sh -c 'python -B -m pytest -q -p no:cacheprovider --tb=line -W ignore {} > /tmp/$(basename {}).txt 2>&1; echo "{}: $(tail -1 /tmp/$(basename {}).txt)"'
grep -hE "^(FAILED|ERROR)" /tmp/test_*.txt | cut -c1-200
python -m ruff check --no-cache --output-format concise --select E,W,F,I,B,UP --ignore E501 --config 'lint.isort.known-first-party=["populace_dynamics"]' $F | tail -20
python -m black -q --diff -l 79 $F && echo "black ran"
