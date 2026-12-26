export PYTHONPATH=$PWD/src:$PWD
T="python -B -m pytest -q -p no:cacheprovider --tb=short -W ignore"
F="src/populace_dynamics/joined/year_store.py src/populace_dynamics/open_population/harness.py tests/joined/test_year_store.py tests/open_population/test_stream_injection.py"
mkdir out
seq 16 26 | timeout 500 xargs -P 4 -I{} python mine/faults.py {} 2>&1 | cut -c1-200
for f in tests/open_population/test_*.py tests/test_aligned_run.py; do echo $f; done | timeout 800 xargs -P 4 -I{} sh -c 'python -B -m pytest -q -p no:cacheprovider --tb=short -W ignore {} > out/$(basename {}).txt 2>&1; echo "{}: $(tail -1 out/$(basename {}).txt)"'
echo "== failures"; grep -hE "^(FAILED|ERROR)" out/test_*.txt | cut -c1-260
echo "== streams"; grep -nE "year_store|open_population/harness" out/test_stream_injection.py.txt | cut -c1-200 | head
echo "== ruff"; python -m ruff check --no-cache --output-format concise --select E,W,F,I,B,UP --ignore E501 --config 'lint.isort.known-first-party=["populace_dynamics"]' $F | tail -20
echo "== black"; python -m black -q --diff -l 79 $F
