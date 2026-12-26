export PYTHONPATH=$PWD/src:$PWD
F="src/populace_dynamics/open_population/origins.py tests/open_population/test_origins.py src/populace_dynamics/joined/yearly_table.py tests/joined/test_yearly_table.py"
python -m black -q --diff -l 79 $F 2>&1 | head -40
python -m ruff check --no-cache --select E,W,F,I,B,UP --ignore E501 --config 'lint.isort.known-first-party=["populace_dynamics"]' $F 2>&1 | tail -15
sha256sum $F
for f in tests/joined/test_*.py tests/open_population/test_*.py; do echo "$f: $(timeout 400 python -m pytest -q -p no:cacheprovider -p no:warnings --tb=line $f 2>&1 | grep '^FAILED\|passed\|failed' | cut -c1-130)"; done
