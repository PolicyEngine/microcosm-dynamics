T="tests/group_breakdowns/test_compared_tables.py tests/group_breakdowns/test_source_groups.py"
python -m pytest -q --tb=line $T; a=$?
python -m black --check -l 79 $T; b=$?
python -m ruff check $T; c=$?
python scripts/count_test_tiers.py; d=$?
python -m pytest -q --tb=line tests/test_tier_policy.py; e=$?
git diff --stat; grep -n "group_breakdowns/test_compared_tables\|group_breakdowns/test_source_groups" tests/tier_counts.json
echo "codes tests $a black $b ruff $c count $d policy $e"
[ $((a+b+c+d+e)) = 0 ]
