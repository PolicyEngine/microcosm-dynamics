set -x
python -m pytest -q tests/test_joined_run_invented.py -ra --durations=5; a=$?
python -m black --check -l 79 scripts/joined_run_invented tests/test_joined_run_invented.py; b=$?
python -m ruff check scripts/joined_run_invented tests/test_joined_run_invented.py; c=$?
python scripts/joined_run_invented/run.py | sed -n 1,80p; d=${PIPESTATUS[0]}
python scripts/count_test_tiers.py; e=$?
git diff --stat; grep -n joined_run tests/tier_counts.json
echo "codes tests $a black $b ruff $c run $d count $e"
[ $((a+b+c+d+e)) = 0 ]
