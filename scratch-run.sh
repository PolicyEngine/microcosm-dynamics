set -u
bad=0
step() { echo; echo "=== $*"; }
step 'both test files'
python -m pytest tests/test_count_test_tiers.py tests/test_tier_policy.py -k 'not given_collected_suite' -q -p no:cacheprovider --tb=short || bad=1
step 'the same where populace.fit can be imported'
mkdir -p "$RUNNER_TEMP/fit/populace" && touch "$RUNNER_TEMP/fit/populace/__init__.py" "$RUNNER_TEMP/fit/populace/fit.py"
PYTHONPATH="$RUNNER_TEMP/fit" python -m pytest tests/test_count_test_tiers.py -q -p no:cacheprovider --tb=short || bad=1
step 'Black and Ruff'
black --check --diff -l 79 scripts/count_test_tiers.py tests/test_tier_policy.py tests/test_count_test_tiers.py || bad=1
ruff check --line-length 79 scripts/count_test_tiers.py tests/test_tier_policy.py tests/test_count_test_tiers.py || bad=1
step 'one old piece at a time'
python mine/faults.py || bad=1
rm -r mine
git diff --quiet -- scripts tests || bad=1
step 'whole count'
cp tests/tier_counts.json "$RUNNER_TEMP/counts.json"
python scripts/count_test_tiers.py > "$RUNNER_TEMP/count.txt" 2>&1 || bad=1
tail -12 "$RUNNER_TEMP/count.txt"
diff "$RUNNER_TEMP/counts.json" tests/tier_counts.json && echo 'no line changed' || bad=1
step 'policy test on the whole suite'
python -m pytest tests -k test__given_collected_suite__then_tiers_match -q -p no:cacheprovider 2>&1 | tail -4
[ "${PIPESTATUS[0]}" = 0 ] || bad=1
echo "bad=$bad"
exit $bad
