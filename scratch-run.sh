#!/bin/bash
# One wrong rule at a time in a copy, and one property test with many seeds.
set -u
export PYTHONDONTWRITEBYTECODE=1
one() { python -m pytest tests/income_resources/test_coverage_classifier.py -q -p no:cacheprovider --hypothesis-seed=$1 -k test_every_result_has_a_reason_that_fits_it > seed-$1.txt 2>&1; echo "seed $1 exit $? $(tail -1 seed-$1.txt)"; }
export -f one
seq 1 40 | xargs -P 4 -I{} bash -c 'one {}' > seeds.txt 2>&1
grep -h -m3 -A3 "Falsifying\|AssertionError\|^E  " $(grep -l "failed" seed-*.txt | head -3) > seed-example.txt
props() { python -m pytest tests/income_resources/test_coverage_classifier.py -q -p no:cacheprovider --hypothesis-seed=$1 -k "TestProperties and not test_every_result" > props-$1.txt 2>&1; echo "properties, seed $1 exit $? $(tail -1 props-$1.txt)"; }
export -f props
seq 101 108 | xargs -P 4 -I{} bash -c 'props {}' > props.txt 2>&1
python scratch_checks/planted.py run > planted.txt 2>&1
tail -3 planted.txt; tail -2 seeds.txt
