#!/usr/bin/env bash
set -u
F="tests/group_breakdowns/test_compared_tables.py tests/group_breakdowns/test_source_groups.py"
python -c "import sys, numpy, pandas; print(sys.version, numpy.__version__, pandas.__version__)"
python -c "import numpy; print('longdouble bytes', numpy.dtype(numpy.longdouble).itemsize)"
python -c "import pyarrow; print('pyarrow', pyarrow.__version__)" 2>&1 | tail -1
sha256sum $F
echo "== black"; black --version; black --check --diff $F 2>&1 | head -150
echo "== ruff"; ruff --version; ruff check $F 2>&1 | tail -40
echo "== both files"; date -u +%T
COLUMNS=200 python -m pytest -q -rf --tb=short --durations=12 -p no:cacheprovider tests/group_breakdowns 2>&1 | tail -150
echo "== helpers"; date -u +%T
python mine/helpers.py 2>&1 | tail -120
echo "== numbers"; python mine/numbers_in_tests.py 2>&1 | tail -80
echo "== faults"; date -u +%T
python mine/faults.py 2>&1 | tail -400
echo "== inside the tests"; date -u +%T
python mine/inside.py 2>&1 | tail -60
echo "== seeds"; date -u +%T
python mine/seeds.py 2>&1 | tail -200
date -u +%T
