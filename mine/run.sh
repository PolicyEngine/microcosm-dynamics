M=src/populace_dynamics/joined/lives_book.py; T=tests/joined/test_lives_book.py
export PYTHONPATH=$PWD/src:$PWD
python --version; ls tests/joined
echo "--- black, ruff"; python -m black -q --check -l 79 $M $T; echo "black $?"
python -m ruff check --no-cache --select E,W,F,I,B,UP --ignore E501 --config 'lint.isort.known-first-party=["populace_dynamics"]' $M $T | tail -3
echo "--- file by file"
for f in tests/joined/test_*.py; do echo "$f: $(python -m pytest -q -rs -p no:cacheprovider --tb=short $f 2>&1 | grep -E '^(SKIPPED|FAILED|[0-9]+ (passed|failed))' | cut -c1-200)"; done
echo "--- wild histories"
for how in mix one early "one dense"; do BUDGET=100 timeout 200 python mine/wild.py 20000 30000 $how 2>&1 | cut -c1-900 | tail -4; done
echo "--- with the tables of the next draft"
mkdir next; cd next; git init -q
git fetch -q --depth 1 https://github.com/PolicyEngine/microcosm-dynamics.git refs/pull/783/head; git rev-parse FETCH_HEAD; cd ..
for p in src/populace_dynamics/joined/yearly_table.py src/populace_dynamics/joined/run_calendar.py tests/joined/test_yearly_table.py tests/joined/test_run_calendar.py; do git -C next show FETCH_HEAD:$p > next/file && cp next/file $p; done
python -m pytest -q -p no:cacheprovider --tb=short $T 2>&1 | grep -E '^(E  |FAILED|ERROR|[0-9]+ (passed|failed))' | cut -c1-300 | tail -40
python mine/expect.py
python -m pytest -q -p no:cacheprovider --tb=short $T 2>&1 | grep -E '^(E  |FAILED|ERROR|[0-9]+ (passed|failed))' | cut -c1-300 | tail
