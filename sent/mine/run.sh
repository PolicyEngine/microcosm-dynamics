ours="src/populace_dynamics/mortality_ses/earnings_check.py src/populace_dynamics/mortality_ses/earnings_check_cases.py tests/mortality_ses/test_earnings_check.py"
begun=$SECONDS
sha256sum $ours
python -m black --check --diff $ours 2>&1 | head -60
python -m ruff check --no-cache $ours
python mine/take_out.py check
echo "--- all tests, $((SECONDS - begun)) seconds in"
python -m pytest -q -p no:warnings -p no:cacheprovider -o tmp_path_retention_policy=none tests/mortality_ses/test_earnings_check.py --durations=5 2>&1 | tail -60
echo "--- lines taken out, $((SECONDS - begun)) seconds in"
python mine/take_out.py $((1000 - SECONDS + begun))
echo "$((SECONDS - begun)) seconds in all"
