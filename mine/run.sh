M=src/populace_dynamics/open_population/origins.py; T=tests/open_population/test_origins.py
F="$M $T src/populace_dynamics/joined/yearly_table.py tests/joined/test_yearly_table.py"
echo "--- black, ruff"; python -m black -q --check -l 79 $F; echo "black $?"
python -m black -l 79 --diff -q $F | head -40
python -m ruff check --no-cache --select E,W,F,I,B,UP --ignore E501 --config 'lint.isort.known-first-party=["populace_dynamics"]' $F | tail -8
PYTHONPATH=src pytest -q -p no:cacheprovider -p no:warnings --tb=short $T 2>&1 | tail -30 | cut -c1-220
export PYTHONPATH=$PWD/src:$PWD
O="tests/joined/test_lives_book.py tests/joined/test_yearly_table.py tests/open_population/test_stream_injection.py"
names() { timeout 400 python -m pytest -q -p no:cacheprovider -p no:warnings --tb=line $O 2>&1 | grep '^FAILED\|^ERROR\|passed\|failed' | cut -c1-230; }
echo "--- three files now"; names
echo "--- the same without the change"; patch -R -s -p1 < mine/mine.patch; echo "patch $?"; mv $M mine/away.py.keep; mv $T mine/awayt.keep
names
mv mine/away.py.keep $M; mv mine/awayt.keep $T; patch -s -p1 < mine/mine.patch; echo "back $?"
echo "--- odd inputs"; timeout 120 python -W ignore mine/sweep.py 2>&1 | tail -40 | cut -c1-220
echo "--- faults"; sum=$(sha256sum $M); DIRECT=1 timeout 700 python mine/faults.py 2>&1 | cut -c1-330
[ "$sum" = "$(sha256sum $M)" ] && echo "module as before"
