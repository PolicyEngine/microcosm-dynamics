# The new tests against a program that has their names and none of the new rules.
date -u
python -m pytest tests/test_joined_run_invented.py -q --tb=line -p no:cacheprovider --durations=8 > red.txt 2>&1
echo "pytest exit $?"
echo "--- passed and failed"
tail -1 red.txt
grep -E "^E  |^/.*: (Assertion|Value|System|Attribute|Type|Key)|DID NOT" red.txt | sed "s#$PWD/##" | cut -c1-230
grep -E "^(FAILED|ERROR)" red.txt | sed -E 's/ - .*//' | cut -c1-200
grep -A9 "slowest" red.txt
date -u
