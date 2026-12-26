M=src/populace_dynamics/open_population/origins.py; T=tests/open_population/test_origins.py
F="$M $T src/populace_dynamics/joined/yearly_table.py tests/joined/test_yearly_table.py"
echo "--- black, ruff"; python -m black -q --check -l 79 $F; echo "black $?"
python -m black -l 79 --diff -q $F | head -60
python -m ruff check --no-cache --select E,W,F,I,B,UP --ignore E501 --config 'lint.isort.known-first-party=["populace_dynamics"]' $F | tail -8
python -m ruff check --no-cache $F | tail -8
export PYTHONPATH=$PWD/src:$PWD
for f in $T tests/joined/test_yearly_table.py tests/joined/test_run_calendar.py; do echo "== $f"; timeout 300 python -m pytest -q -p no:cacheprovider -p no:warnings --tb=short $f 2>&1 | grep -v '^\.*\s*\[' | tail -30 | cut -c1-220; done
echo "--- odd inputs"; timeout 120 python -W ignore mine/sweep.py 2>&1 | tail -20 | cut -c1-220
echo "--- faults"; sum=$(sha256sum $M); DIRECT=1 timeout 500 python mine/faults.py 2>&1 | cut -c1-200
[ "$sum" = "$(sha256sum $M)" ] && echo "module as before"
