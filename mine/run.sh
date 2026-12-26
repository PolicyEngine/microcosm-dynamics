M=src/populace_dynamics/open_population/origins.py; T=tests/open_population/test_origins.py
F="$M $T src/populace_dynamics/joined/yearly_table.py tests/joined/test_yearly_table.py"
echo "--- black, ruff"; python -m black -q --check -l 79 $F; echo "black $?"
python -m black -l 79 --diff -q $F | head -60
python -m ruff check --no-cache --select E,W,F,I,B,UP --ignore E501 --config 'lint.isort.known-first-party=["populace_dynamics"]' $F | tail -15
export PYTHONPATH=$PWD/src:$PWD
echo "--- origins"
python -m pytest -q -p no:cacheprovider --tb=short -rs --durations=6 $T 2>&1 | grep -v '^\.*\s*\[' | tail -120 | cut -c1-220
echo "--- joined and open_population, file by file"
for f in tests/joined/test_*.py tests/open_population/test_*.py; do echo "$f: $(timeout 300 python -m pytest -q -p no:cacheprovider --tb=line $f 2>&1 | tail -1)"; done
echo "--- odd inputs"; timeout 120 python mine/sweep.py 2>&1 | tail -40 | cut -c1-220
