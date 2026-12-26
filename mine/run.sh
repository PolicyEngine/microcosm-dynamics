export PYTHONPATH=$PWD/src:$PWD
for f in tests/joined/test_*.py tests/open_population/test_*.py; do echo "$f: $(timeout 400 python -m pytest -q -p no:cacheprovider -p no:warnings --tb=line $f 2>&1 | grep '^FAILED\|passed\|failed' | cut -c1-120)"; done
