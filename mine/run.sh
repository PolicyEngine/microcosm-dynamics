export PYTHONPATH=$PWD/src:$PWD
T="python -B -m pytest -q -p no:cacheprovider --tb=short -W ignore"
F="src/populace_dynamics/joined/year_store.py src/populace_dynamics/open_population/harness.py tests/joined/test_year_store.py tests/open_population/test_stream_injection.py"
mkdir out; getconf _NPROCESSORS_ONLN
seq 1 15 | timeout 500 xargs -P 4 -I{} python mine/faults.py {} 2>&1 | cut -c1-200
echo "== store alone"; timeout 500 $T tests/joined/test_year_store.py --durations=6 -k "not drawn_villages" 2>&1 | grep -E "^(E  |FAILED|ERROR)|passed|failed|s call" | cut -c1-190
echo "== profile"; python -B -m cProfile -s tottime -m pytest -q -p no:cacheprovider -W ignore "tests/joined/test_year_store.py::test_drawn_villages[3]" 2>&1 | grep -A24 "tottime" | cut -c1-130
(timeout 600 $T mine/test_sweep.py > out/d 2>&1; tail -4 out/d | cut -c1-200 > out/d2) &
(timeout 600 $T tests/open_population > out/b 2>&1) &
(timeout 600 $T tests/joined/test_lives_book.py > out/c 2>&1) &
wait
echo "== sweep"; cat out/d2
echo "== open_population"; grep -E "^(FAILED|ERROR)|passed" out/b | cut -c1-260
grep -E "^E  " out/b | cut -c1-200 | head -30
echo "== lives_book"; grep -E "^(FAILED|ERROR)|passed" out/c | cut -c1-260
echo "== with the harness as it was"
ls old/src/populace_dynamics/open_population/harness.py && { cp src/populace_dynamics/open_population/harness.py out/h.py; cp old/src/populace_dynamics/open_population/harness.py src/populace_dynamics/open_population/harness.py
timeout 300 $T $(grep -E "^FAILED" out/b | sed 's/^FAILED //; s/ - .*//' | tr '\n' ' ') 2>&1 | grep -E "^(FAILED|ERROR)|passed|failed" | cut -c1-200; cp out/h.py src/populace_dynamics/open_population/harness.py; }
echo "== ruff"; python -m ruff check --no-cache --output-format concise --select E,W,F,I,B,UP --ignore E501 --config 'lint.isort.known-first-party=["populace_dynamics"]' $F | tail -20
echo "== black"; python -m black -q --diff -l 79 $F
