export PYTHONPATH=$PWD/src:$PWD
F="src/populace_dynamics/open_population/origins.py tests/open_population/test_origins.py src/populace_dynamics/joined/yearly_table.py tests/joined/test_yearly_table.py"
python -m black -q --diff -l 79 $F 2>&1 | head -60
python -m ruff check --no-cache --select E,W,F,I,B,UP --ignore E501 --config 'lint.isort.known-first-party=["populace_dynamics"]' $F 2>&1 | tail -15
sha256sum src/populace_dynamics/open_population/origins.py
python -m pytest -q -p no:cacheprovider -p no:warnings --tb=short tests/open_population/test_origins.py 2>&1 | tail -30
timeout 300 python mine/cases.py 2>&1 | tail -60
timeout 600 python mine/faults.py arrivals_births_without_draw provenance_shared alignment_shared sum_not_fsum dead_father_not_counted_again dead_father_over_living child_of_any_entry 2>&1 | tail -20
sha256sum src/populace_dynamics/open_population/origins.py
