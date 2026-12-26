export PYTHONPATH=$PWD/src:$PWD
F="src/populace_dynamics/joined/year_store.py src/populace_dynamics/open_population/harness.py tests/joined/test_year_store.py tests/open_population/test_stream_injection.py"
python -B -m pytest -q -p no:cacheprovider --tb=short -W ignore -rP mine/test_probe.py 2>&1 | grep -E "^(E  |FAILED|ERROR|\{|\[|\(|mine/|[0-9]+ (passed|failed))" | cut -c1-420 | head -70
python -B -m pytest -q -p no:cacheprovider --tb=short -W ignore tests/joined/test_year_store.py -k "not drawn" 2>&1 | tail -15 | cut -c1-300
python -m black -q --diff -l 79 $F | head -40
python -m ruff check --no-cache --output-format concise --select E,W,F,I,B,UP --ignore E501 --config 'lint.isort.known-first-party=["populace_dynamics"]' $F | tail -5
