#!/bin/bash
# Lint, format check and the coverage tests, each test file in its own process, four at a time.
set -u
mkdir -p out-ce3
ruff check src/populace_dynamics/income_resources/coverage_*.py tests/income_resources/test_coverage_*.py > out-ce3/ruff.txt 2>&1; echo "ruff $?" > out-ce3/summary.txt
black --check src/populace_dynamics/income_resources/coverage_*.py tests/income_resources/test_coverage_*.py > out-ce3/black.txt 2>&1; echo "black $?" >> out-ce3/summary.txt
one() {
  f=$1; b=$(basename "$f" .py)
  timeout 3000 python -m pytest "$f" -q -p no:cacheprovider --durations=5 > "out-ce3/$b.txt" 2>&1
  echo "$b exit $? $(tail -1 "out-ce3/$b.txt")" >> out-ce3/summary.txt
}
export -f one
ls tests/income_resources/test_coverage_*.py $(cat extra-tests.txt 2>/dev/null) | xargs -P 4 -I{} bash -c 'one {}'
cat out-ce3/summary.txt
! grep -qE 'ruff [1-9]|black [1-9]|exit [1-9]' out-ce3/summary.txt
