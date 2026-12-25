#!/bin/bash
# The same three test files on master as it stands. Names and results only.
mkdir -p out-doc
for f in tests/test_covered_earnings_membership_adjudication.py tests/estimates/test_covered_earnings_correction_registry.py tests/test_build_covered_earnings_source_identity_evidence.py; do
  timeout 1500 python -m pytest "$f" -q -p no:cacheprovider --tb=no > out-doc/log.txt 2>&1; echo "$f exit $? $(tail -1 out-doc/log.txt | cut -c1-120)"
  grep -oE '^(FAILED|ERROR) [^ ]+' out-doc/log.txt | sort
done > out-doc/summary.txt
cat out-doc/summary.txt
