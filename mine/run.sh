export PYTHONPATH=$PWD/src:$PWD
Y=src/populace_dynamics/joined/yearly_table.py
ls old/$Y && diff old/$Y $Y | grep -c '^[<>]'
cp old/$Y $Y; rm src/populace_dynamics/open_population/origins.py tests/open_population/test_origins.py
grep -c '"origins"' $Y
python -m pytest -q -p no:cacheprovider -p no:warnings --tb=line tests/open_population/test_stream_injection.py "tests/joined/test_lives_book.py::test_an_event_that_the_roster_knows_nothing_of" 2>&1 | grep '^FAILED\|passed\|failed' | cut -c1-130
