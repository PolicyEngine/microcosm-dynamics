#!/bin/bash
# Who reads docs/design/covered_earnings_v2.md? By name, by its old hash, or with all documents of that folder. Then run the tests that fit. File names and results only.
set -u
mkdir -p out-doc
{
  echo "control: files naming coverage_rules.json: $(grep -rl 'coverage_rules' --include='*.py' tests scripts src | wc -l)"
  echo "name without ending, all kinds of file:"; grep -rlI 'covered_earnings_v2' --exclude-dir=.git . | sort | head -40
  echo "old hash:"; grep -rlIE '3827f3c1fe4e0a41ac24d426b30ab9842cb24493bf96460bdb4b68e7726ad0a1|5a94516309b1179a92d31b94aefe760012a0a92e' --exclude-dir=.git . | sort | head
  echo "tests over the whole folder docs/design:"; grep -rlE "docs.{0,12}design.{0,40}(glob|iterdir|rglob)|(glob|rglob)\(.{0,20}\.md" --include='*.py' tests scripts | sort | head -40
} > out-doc/readers.txt
{ ls tests/test_covered_payroll.py tests/test_covered_earnings_*.py tests/test_build_covered_earnings_*.py tests/estimates/test_covered_earnings_*.py tests/data/test_psid_covered_earnings_registry.py tests/data/test_historical_coverage_rule_validation.py tests/income_resources/test_aggregate_coverage.py 2>/dev/null
  grep -E '^\.?/?tests/.*test_[^/]*\.py$' out-doc/readers.txt | sed 's|^\./||'
  sed -n '/whole folder/,$p' out-doc/readers.txt | grep -E '^tests/.*test_'; } | sort -u > out-doc/run.txt
echo "tests $(wc -l < out-doc/run.txt)" > out-doc/summary.txt
one() { timeout 1500 python -m pytest "$1" -q -p no:cacheprovider --tb=no > "out-doc/log.$$.txt" 2>&1; rc=$?; { echo "$1 exit $rc $(tail -1 out-doc/log.$$.txt | cut -c1-120)"; grep -oE '^(FAILED|ERROR) [^ ]+' "out-doc/log.$$.txt" | head -5; } >> out-doc/summary.txt; }
export -f one
xargs -P 4 -I{} bash -c 'one {}' < out-doc/run.txt
cat out-doc/readers.txt out-doc/summary.txt
! grep -qE 'exit [1-9]' out-doc/summary.txt
