#!/bin/bash
set -u
python - <<'P'
import sys, numpy, pandas
print(sys.version.split()[0], numpy.__version__, pandas.__version__)
print("longdouble bytes", numpy.dtype(numpy.longdouble).itemsize)
try:
    import pyarrow
    print("pyarrow", pyarrow.__version__)
except ImportError:
    print("no pyarrow")
P
ls; sha256sum tests/group_breakdowns/test_*.py src/populace_dynamics/group_breakdowns/*.py
black --check -l 79 tests/group_breakdowns/test_compared_tables.py tests/group_breakdowns/test_source_groups.py
ruff check --isolated --line-length 79 --select E,W,F,I,B,UP --ignore E501 --config 'src=["src"]' tests/group_breakdowns
time python -m pytest -q -p no:cacheprovider --durations=5 tests/group_breakdowns 2>&1 | tail -20
PYTHONPATH=src:. python mine/helpers.py
python mine/drive.py
