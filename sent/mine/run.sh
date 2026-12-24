#!/usr/bin/env bash
set -u
F="tests/group_breakdowns/test_compared_tables.py tests/group_breakdowns/test_source_groups.py"
sha256sum $F
black --check $F 2>&1 | tail -2; ruff check $F 2>&1 | tail -3
date -u +%T
COLUMNS=200 python -m pytest -q -rf --tb=short -p no:cacheprovider tests/group_breakdowns 2>&1 | tail -20
date -u +%T
python mine/helpers.py 2>&1 | grep -v "^holds"
python mine/helpers.py 2>&1 | grep "at the worst\|at least"
date -u +%T
python mine/inside.py 2>&1 | tail -150
date -u +%T
