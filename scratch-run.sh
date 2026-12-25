#!/bin/bash
# Which tests read docs/design/covered_earnings_v2.md, directly or through a script or module that names it? Run them. Names and results only.
set -u
mkdir -p out-doc
grep -rlE 'covered_earnings_v2' --include='*.py' tests scripts src | sort > out-doc/readers.txt
grep '^tests/' out-doc/readers.txt > out-doc/tests.txt
for f in $(grep -v '^tests/' out-doc/readers.txt); do
  grep -rlwE "$(basename "$f" .py)" --include='test_*.py' tests
done >> out-doc/tests.txt
grep -E '/test_[^/]*\.py$' out-doc/tests.txt | sort -u > out-doc/run.txt
echo "readers $(wc -l < out-doc/readers.txt), tests $(wc -l < out-doc/run.txt)" > out-doc/summary.txt
one() { timeout 1200 python -m pytest "$1" -q -p no:cacheprovider --tb=no > out-doc/log.$$.txt 2>&1; rc=$?; { echo "$1 exit $rc $(tail -1 out-doc/log.$$.txt | cut -c1-120)"; grep -oE '^(FAILED|ERROR) [^ ]+' out-doc/log.$$.txt | head -5; } >> out-doc/summary.txt; }
export -f one
xargs -P 4 -I{} bash -c 'one {}' < out-doc/run.txt
cat out-doc/readers.txt out-doc/summary.txt
! grep -qE 'exit [1-9]' out-doc/summary.txt
