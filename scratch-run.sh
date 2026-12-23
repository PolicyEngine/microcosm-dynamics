set -u
bad=0
step() { echo; echo "=== $*"; }

step the script's existing tests
cat tests/test_count_test_tiers.py
step how the four modules skip
grep -n importorskip tests/test_forward_earnings_p2_exact.py tests/test_forward_earnings_p2_recovery.py tests/test_track_b_s1_experiments.py tests/test_track_b_s1_invariants.py
step other mentions
grep -nE 'count_test_tiers|tier_counts|README-tiers' tests/conftest.py tests/test_benchmarks.py tests/test_track_b_b0_1_audit_record.py tests/test_track_b_b0_1_review_root.py tests/test_track_b_b0_2_counts.py scripts/build_amendment13_tier2_repairs.py scripts/track_b_b0_1_exposure_inventory.py scripts/build_benchmark_tranche2_evaluation.py benchmarks/schema.py benchmarks/build_registry.py gates.yaml | cut -c1-220
step the script's existing tests, run
python -m pytest tests/test_count_test_tiers.py -q -p no:cacheprovider --tb=short || bad=1
step Black and Ruff
black --check --diff -l 79 scripts/count_test_tiers.py tests/test_tier_policy.py || bad=1
ruff check --line-length 79 scripts/count_test_tiers.py tests/test_tier_policy.py || bad=1
step help
python scripts/count_test_tiers.py --help || bad=1
step new tests
python -m pytest tests/test_tier_policy.py -k 'not given_collected_suite' -q -p no:cacheprovider --durations=5 || bad=1
step whole count
cp tests/tier_counts.json "$RUNNER_TEMP/counts.json"
time python scripts/count_test_tiers.py > "$RUNNER_TEMP/count.txt" 2>&1; code=$?
echo "exit $code"; [ $code = 0 ] || bad=1; tail -30 "$RUNNER_TEMP/count.txt"
step the counts that changed
diff "$RUNNER_TEMP/counts.json" tests/tier_counts.json
step policy test on the whole suite
time python -m pytest tests -k test__given_collected_suite__then_tiers_match -q -p no:cacheprovider > "$RUNNER_TEMP/policy.txt" 2>&1; code=$?
echo "exit $code"; [ $code = 0 ] || bad=1; tail -15 "$RUNNER_TEMP/policy.txt"
step done
echo "bad=$bad"
exit $bad
