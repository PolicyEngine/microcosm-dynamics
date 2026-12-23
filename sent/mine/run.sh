find . -type f | grep -v '\.pyc$' | sort | head -60
python -c 'import populace_dynamics, sys; print(populace_dynamics.__file__, sys.version.split()[0])'
python -m pytest -q --tb=no -p no:cacheprovider tests/group_breakdowns 2>&1 | tail -3
