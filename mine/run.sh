python -m pytest -q -p no:cacheprovider --tb=short tests/joined/test_run_calendar.py tests/joined/test_yearly_table.py 2>&1 | tail -15
ls old/src/populace_dynamics/joined; for f in run_calendar yearly_table; do cmp old/src/populace_dynamics/joined/$f.py src/populace_dynamics/joined/$f.py && echo same; done
