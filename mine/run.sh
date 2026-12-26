export PYTHONPATH=$PWD/src:$PWD
T="python -B -m pytest -q -p no:cacheprovider --tb=short -W ignore"
F="src/populace_dynamics/joined/year_store.py src/populace_dynamics/open_population/harness.py tests/joined/test_year_store.py tests/open_population/test_stream_injection.py"
mkdir out
seq 16 26 | timeout 500 xargs -P 4 -I{} python mine/faults.py {} 2>&1 | cut -c1-200
(timeout 700 $T tests/joined/test_year_store.py > out/a 2>&1) &
(timeout 700 $T -vv tests/open_population/test_stream_injection.py -k "only_the_known or run_or_named" > out/b 2>&1) &
wait
echo "== store"; grep -E "^(E  |FAILED|ERROR)|passed|failed" out/a | cut -c1-190
echo "== streams: lines about the files of this change"; grep -nE "year_store|open_population/harness" out/b | cut -c1-200 | head; grep -E "^E +AssertionError: \[" out/b | cut -c1-600; tail -4 out/b | cut -c1-200
echo "== ruff"; python -m ruff check --no-cache --output-format concise --select E,W,F,I,B,UP --ignore E501 --config 'lint.isort.known-first-party=["populace_dynamics"]' $F | tail -20
echo "== black"; python -m black -q --diff -l 79 $F
