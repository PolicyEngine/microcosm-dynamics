export PYTHONPATH=$PWD/src:$PWD
F="src/populace_dynamics/joined/year_store.py src/populace_dynamics/open_population/harness.py tests/joined/test_year_store.py tests/open_population/test_stream_injection.py"
python -B -m pytest -q -p no:cacheprovider --tb=short -W ignore mine/test_probe.py 2>&1 | grep -E "^(E  |FAILED|ERROR|[0-9]+ (passed|failed))" | cut -c1-300 | head
timeout 1000 python -B mine/faults.py
python -m black -q --diff -l 79 $F | head -40
python -m ruff check --no-cache --output-format concise --select E,W,F,I,B,UP --ignore E501 --config 'lint.isort.known-first-party=["populace_dynamics"]' $F | tail -5
